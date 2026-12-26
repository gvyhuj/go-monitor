"""Acceptance fixtures are synthetic and must never be deployed as production prices."""
from datetime import datetime,timedelta
import json,base64
import pytest
from core import db,observatory as ob,yahoo,sitebuild,ghinbox

@pytest.fixture
def database(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DATA_DIR',tmp_path);monkeypatch.setattr(db,'DB_PATH',tmp_path/'t.db');db.init_db()
    with db.connect() as conn:
        yield conn

def minute(c,s,t,p):
    c.execute('INSERT OR REPLACE INTO minute_bars(symbol,ts,open,high,low,close,volume,source) VALUES (?,?, ?,?,?,?,1,?)',(s,t,p,p,p,p,'fixture'))

def prices(c):
    for s,p in [('X',100),('KOSDAQ',1000)]:
        for time,m in [('09:27',1),('09:28',1.02),('09:58',1.03),('10:28',1.06)]:
            minute(c,s,'2026-10-06T'+time,p*m)

def row(a='a',title='광학미러 공급 계약',ts='2026-10-06T09:28'):
    return {'id':a,'title':title,'ts':ts,'kind':'ext','time_quality':'ok'}

def article(c,a,story=None):
    if story and story != a:
        c.execute('INSERT OR IGNORE INTO article_links(a,b) VALUES(?,?)',(a,story))
    c.execute('INSERT INTO articles(id,symbol,ts,title,story,url,time_from) VALUES (?,?,?,?,?,?,?)',(a,'X','2026-10-06T09:28','광학미러 공급 계약',story,'https://example.org/'+a,'page'))

def event(c,a='a'):
    return ob.ensure_event(c,a,'fixture','manual')

def test_T01_pre_publication_base(database):
    prices(database);o=ob.observe(database,'X','2026-10-06T09:28')['intraday']
    assert o['base_own']==100 and o['base_own_time']=='2026-10-06T09:27'
    assert o['base_lag_minutes']==1 and o['steps']['30']['own']==pytest.approx(.03)

def test_T02_stale_base_rejected(database):
    prices(database);database.execute("DELETE FROM minute_bars WHERE ts LIKE '%09:27'")
    minute(database,'X','2026-10-06T09:20',100)
    o=ob.observe(database,'X','2026-10-06T09:28')['intraday']
    assert o['base_own'] is None and o['steps']['30']['own'] is None

@pytest.mark.parametrize('iv',[5,60])
def test_T03_completed_coarse(iv):
    p=yahoo.completed_points([('2026-10-06T09:00',100)],iv)
    assert p[0][0]==(datetime(2026,10,6,9)+timedelta(minutes=iv)).isoformat(timespec='minutes')

def test_T04_missing_endpoint(database):
    prices(database);database.execute("DELETE FROM minute_bars WHERE ts LIKE '%09:58'")
    o=ob.observe(database,'X','2026-10-06T09:28')['intraday']['steps']
    assert o['30']['own'] is None and o['60']['own']==pytest.approx(.06)

def test_T05_missing_index_endpoint(database):
    prices(database);database.execute("DELETE FROM minute_bars WHERE symbol='KOSDAQ' AND ts LIKE '%09:58'")
    s=ob.observe(database,'X','2026-10-06T09:28')['intraday']['steps']['30']
    assert s['own']==pytest.approx(.03) and s['kq'] is None and s['diff'] is None

@pytest.mark.parametrize('ts,day,mode',[('2026-10-06T08:00','2026-10-06','open'),('2026-10-06T15:01','2026-10-07','late'),('2026-10-10T12:00','2026-10-12','open')])
def test_T06_exchange_calendar(database,ts,day,mode):
    for d in ['2026-10-05','2026-10-06','2026-10-07','2026-10-12']:
        for s,p in [('X',100),('KOSDAQ',1000)]: database.execute('INSERT INTO daily_bars(symbol,date,close) VALUES(?,?,?)',(s,d,p))
    o=ob.observe(database,'X',ts);assert o['day']==day and o['mode']==mode and o['start'].endswith('09:00:00')

def test_T07_mismatched_base_times(database):
    prices(database);database.execute("DELETE FROM minute_bars WHERE symbol='KOSDAQ'")
    database.executemany('INSERT INTO coarse_bars(symbol,interval,ts,close) VALUES (?,?,?,?)',[('KOSDAQ',5,'2026-10-06T09:20',1000),('KOSDAQ',5,'2026-10-06T09:53',1010)])
    f=ob.observe(database,'X','2026-10-06T09:28')['intraday']
    assert f['base_kq_time']=='2026-10-06T09:25' and not f['comparable']
    assert f['steps']['30']['kq']==pytest.approx(.01) and f['steps']['30']['diff'] is None

def test_T08_explicit_story_and_disclosure_merge(database):
    for a in ['a','b','c']:article(database,a,'a')
    ds,_=ob.build(database,'X',[row('a'),row('b'),row('c')]);assert len(ds)==1
    eid=next(iter(ds));did=event(database,'d123')
    ob.mutate(database,{'type':'news_event_link','event_id':eid,'other_id':did,'reason':'같은 계약 공시 확인'})
    assert ob.resolve(database,did)==eid
    assert database.execute('SELECT COUNT(*) FROM news_event_members WHERE event_id=?',(eid,)).fetchone()[0]==4

def test_T09_same_day_separate_contracts(database):
    ds,_=ob.build(database,'X',[row('a','계약 A'),row('b','계약 B')]);assert len(ds)==2

def test_T10_representative_change_notes_and_alias(database):
    article(database,'a','a');article(database,'b','a')
    ds,_=ob.build(database,'X',[row('a')]);eid=next(iter(ds))
    ob.mutate(database,{'type':'news_event_note','event_id':eid,'body':'당시 기록','kind':'ai_analysis'})
    ds,_=ob.build(database,'X',[row('b','변경된 제목')]);assert next(iter(ds))==eid and ds[eid]['notes'][0]['body']=='당시 기록'

def test_T11_unknown_time(database):
    prices(database);r=row();r['untimed']=True
    ds,_=ob.build(database,'X',[r]);d=next(iter(ds.values()));assert d['first_public_at'] is None and d['observation']['intraday'] is None

def daily(c,count=60):
    start=datetime(2026,8,3);days=[]
    while len(days)<count:
        if start.weekday()<5:days.append(start.date().isoformat())
        start+=timedelta(days=1)
    for i,d in enumerate(days):
        for s,p in [('X',100+i),('KOSDAQ',1000+i)]:c.execute('INSERT INTO daily_bars(symbol,date,close) VALUES(?,?,?)',(s,d,p))
    return days

def test_T12_five_twenty_actual_ranges(database):
    days=daily(database);a=ob.daily_window(database,'X',days[25],5);b=ob.daily_window(database,'X',days[25],20)
    assert len(a['points'])==11 and len(b['points'])==41 and a['base_day']==days[24]
    assert a['post']['own']==pytest.approx(130/124-1) and b['post']['own']==pytest.approx(145/124-1)

def test_T13_future_pending(database):
    days=daily(database,8);w=ob.daily_window(database,'X',days[-1],20)
    assert w['status']=='pending' and w['post']['own'] is None and max(p['offset'] for p in w['points'])==0

def test_T14_summary_chart_same_observation(database):
    prices(database);rows=[row()];ds,_=ob.build(database,'X',rows);d=next(iter(ds.values()))
    step=rows[0]['steps']['30']['own'];point=next(p[1] for p in rows[0]['path']['own'] if p[0]==30)
    assert step==point==d['observation']['intraday']['steps']['30']['own']

def test_T17_append_only_note_revision_and_idempotency(database):
    eid=event(database)
    a={'type':'news_event_note','event_id':eid,'body':'당시 AI 기록','kind':'ai_analysis','request_id':'req-1','analysis_at':'2026-10-06T11:00','snapshot':{'version':'v1'}}
    ob.mutate(database,a);ob.mutate(database,a)
    ob.mutate(database,{**a,'request_id':'req-2','body':'사후 확인','kind':'retrospective_review','revision_parent_id':'req-1'})
    records=database.execute('SELECT payload FROM news_event_notes ORDER BY id').fetchall()
    assert len(records)==2 and json.loads(records[0][0])['body']=='당시 AI 기록'
    assert json.loads(records[1][0])['revision_parent_id']=='req-1'

def test_T19_migration_keeps_existing_rows(database):
    prices(database);article(database,'a');n=database.execute('SELECT count(*) FROM minute_bars').fetchone()[0]
    ob.migrate(database);ob.migrate(database)
    assert database.execute('SELECT count(*) FROM minute_bars').fetchone()[0]==n
    assert database.execute('SELECT count(*) FROM articles').fetchone()[0]==1

def test_T20_encrypted_static_and_inbox(database,tmp_path):
    eid=event(database);item={'type':'news_event_note','event_id':eid,'body':'PRIVATE NOTE SENTINEL','kind':'ai_analysis'}
    key=sitebuild.derive_key('synthetic-test-password',b'test-salt-only')
    sealed=base64.b64encode(sitebuild.encrypt(key,json.dumps(item).encode())).decode()
    issue={'title':'[요청] test','body':'```enc\n'+sealed+'\n```'}
    parsed=ghinbox.parse(issue,lambda text:json.loads(sitebuild.decrypt(key,base64.b64decode(text))))
    ob.mutate(database,parsed)
    output=tmp_path/'site';sitebuild.build(output,'synthetic-test-password',b'test-salt-only', [('observation:'+eid,json.dumps(item),False)])
    for f in output.rglob('*'):
        if f.is_file():assert b'PRIVATE NOTE SENTINEL' not in f.read_bytes()
    assert json.loads(sitebuild.read_item(key,(output/'d'/sitebuild.file_name('observation:'+eid)).read_bytes()))==item

def test_T22_missing_market_not_zero(database,monkeypatch):
    from core import causes,articles
    monkeypatch.setattr(articles,'decompose',lambda *a:None)
    assert causes._decompose_window('X',datetime(2026,10,6).date(),.05,None,False) is None

def test_T24_independent_decimal_price_reproduction(database):
    from decimal import Decimal
    prices(database);s=ob.observe(database,'X','2026-10-06T09:28')['intraday']['steps']['60']
    expected=float(Decimal('106')/Decimal('100')-1)
    assert s['own']==pytest.approx(expected,abs=1e-12)

def test_split_preserves_original_notes_and_members(database):
    article(database,'a','a');article(database,'b','a');ds,_=ob.build(database,'X',[row('a')]);eid=next(iter(ds))
    ob.mutate(database,{'type':'news_event_split','event_id':eid,'member_id':'b','reason':'서로 다른 계약'})
    assert database.execute('SELECT COUNT(DISTINCT event_id) FROM news_event_members').fetchone()[0]==2

def test_revision_snapshots_only_change_when_observations_change(database):
    prices(database);ob.build(database,'X',[row()]);ob.build(database,'X',[row()])
    assert database.execute('SELECT COUNT(*) FROM news_event_observations').fetchone()[0]==1
    minute(database,'X','2026-10-06T09:58',105);ob.build(database,'X',[row()])
    assert database.execute('SELECT COUNT(*) FROM news_event_observations').fetchone()[0]==2

def test_T23_documentation_matches_disabled_event_study():
    from pathlib import Path
    from core import articles
    assert articles.EVENT_STUDY is False
    readme=Path('README.md').read_text('utf8')
    assert 'EVENT_STUDY = False' in readme and '단순 KOSDAQ 대비 차이(%p)' in readme
    assert '기사별 사건연구/유의성 판정은 비활성' in readme

def test_source_boundaries_are_retained_in_summary(database):
    prices(database)
    database.execute("UPDATE minute_bars SET source='different_feed' WHERE ts LIKE '%09:58'")
    rows=[row()];ob.build(database,'X',rows)
    assert next(p for p in rows[0]['path']['own'] if p[0]==30)[3]=='different_feed'

def test_invalid_note_parent_cannot_attach_to_other_event(database):
    eid=event(database)
    with pytest.raises(ValueError,match='수정 대상'):
        ob.mutate(database,{'type':'news_event_note','event_id':eid,'kind':'ai_analysis','body':'x','revision_parent_id':'nonexistent'})

def test_legacy_identity_and_ai_records_survive_candidate_change(database):
    for a in ['a','b']: article(database,a)
    eid=event(database,'a')
    ob.ensure_event(database,'b','old auto group','story:a',['a'])
    ob.mutate(database,{'type':'news_event_note','event_id':eid,'kind':'ai_analysis','body':'preserve'})
    ds,_=ob.build(database,'X',[row('a'),row('b')])
    assert ds[eid]['identity_status']=='review_required'
    assert ds[eid]['notes'][0]['body']=='preserve'
    assert len(ds[eid]['members'])==2

def test_earlier_external_article_does_not_reclassify_press_release(database):
    article(database,'a');article(database,'b','a')
    database.execute("UPDATE articles SET ts='2026-10-06T10:00',kind_override='pr' WHERE id='b'")
    rows=[row('a')]
    ds,_=ob.build(database,'X',rows);d=next(iter(ds.values()))
    assert rows[0]['kind']=='pr'
    assert d['event_kind']=='company_press_release'
    assert d['first_public_at']=='2026-10-06T09:28'
    assert d['pr_distributed_at'] is None
    ob.mutate(database,{'type':'news_event_meta','event_id':d['event_id'],'pr_distributed_at':'2026-10-06T09:50','time_source':'당사 배포 기록'})
    ds,_=ob.build(database,'X',[row('a')])
    assert ds[d['event_id']]['pr_distributed_at']=='2026-10-06T09:50:00'

@pytest.mark.parametrize('own,kq,bm',[(.04,.01,1),(.01,.03,2),(0,.02,0),(-.01,.02,1)])
def test_unbounded_contributions_and_zero_coefficients(database,monkeypatch,own,kq,bm):
    # 몫 나누기 = 시장 몫 + 고유 몫 (업종 몫은 계산하지 않음)
    from core import causes,articles
    monkeypatch.setattr(articles,'decompose',lambda *a:{'beta_market':bm})
    d=causes._decompose_window('X',datetime(2026,10,6).date(),own,kq,False)
    assert d['market']==pytest.approx(bm*kq) and 'sector' not in d
    assert d['market']+d['specific']==pytest.approx(own)
    text=causes._desk(d,None,None,False,[],{"ok":False,"text":"없음"},None,None,None,None,1)[0]['text']
    assert text.count('%p')==2 and '업종' not in text and '추정' in text and '원인을 확정하지' in text

def test_similar_titles_are_grouped_as_before(database):
    # 사용자가 쓰던 묶음 방식 유지: 제목이 비슷한 같은 소식은 한 묶음(story)
    from core import articles
    for a in ['a','b']: article(database,a)
    database.commit()
    articles.group_stories('X')
    assert database.execute('SELECT COUNT(DISTINCT story) FROM articles').fetchone()[0]==1

@pytest.mark.parametrize('kind',ob.KINDS)
def test_confirmed_source_classification_is_retained(database,kind):
    article(database,'a')
    eid=event(database,'a')
    ob.mutate(database,{'type':'news_event_meta','event_id':eid,'event_kind':kind,
                        'publisher':'확인 발행 주체','primary_source_url':'https://example.org/source'})
    ds,_=ob.build(database,'X',[row('a')])
    assert ds[eid]['event_kind']==kind
    assert ds[eid]['primary_source_url']=='https://example.org/source'
    assert ds[eid]['history'][0]['action']=='news_event_meta'

def test_automatic_company_article_keeps_press_release_classification(database):
    article(database,'a');article(database,'b')
    rows=[{**row('a'),'kind':'company'},row('b')]
    ds,_=ob.build(database,'X',rows)
    assert [r['kind'] for r in rows]==['company','ext']
    assert {d['event_kind'] for d in ds.values()}=={'company_press_release','external_article'}

def test_explicit_event_kind_still_overrides_row_kind(database):
    article(database,'a')
    eid=event(database,'a')
    ob.mutate(database,{'type':'news_event_meta','event_id':eid,'event_kind':'external_article'})
    rows=[{**row('a'),'kind':'company'}]
    ds,_=ob.build(database,'X',rows)
    assert rows[0]['kind']=='ext' and ds[eid]['event_kind']=='external_article'

def test_three_kinds_only():
    assert ob.KINDS==('company_press_release','external_article','disclosure')

def test_legacy_company_announcement_reads_as_external_article_and_is_preserved(database):
    article(database,'a')
    eid=event(database,'a')
    # A record saved by the earlier four-kind build, written directly so the stored value is untouched.
    database.execute('UPDATE news_events SET metadata=? WHERE id=?',(json.dumps({'event_kind':'external_company_announcement','publisher':'고객사'}),eid))
    database.execute("INSERT INTO news_event_history(event_id,changed_at,action,payload) VALUES(?,?,?,?)",
                     (eid,'2026-10-20T10:00:00+09:00','news_event_meta',json.dumps({'before':{},'after':{'event_kind':'external_company_announcement'}})))
    database.execute("UPDATE articles SET kind_override='external_company_announcement' WHERE id='a'")
    rows=[row('a')]
    ds,_=ob.build(database,'X',rows)
    assert ds[eid]['event_kind']=='external_article' and rows[0]['kind']=='ext'
    assert ds[eid]['legacy_event_kind']=='external_company_announcement'
    assert ds[eid]['publisher']=='고객사'
    assert {m['kind'] for m in ds[eid]['members']}=={'ext'}
    stored=database.execute('SELECT metadata FROM news_events WHERE id=?',(eid,)).fetchone()[0]
    assert json.loads(stored)['event_kind']=='external_company_announcement'
    assert database.execute("SELECT kind_override FROM articles WHERE id='a'").fetchone()[0]=='external_company_announcement'
    assert any('external_company_announcement' in h['payload'] for h in ds[eid]['history'])

def test_legacy_kind_request_is_saved_as_external_article(database):
    article(database,'a')
    eid=event(database,'a')
    ob.mutate(database,{'type':'news_event_meta','event_id':eid,'event_kind':'external_company_announcement'})
    meta=json.loads(database.execute('SELECT metadata FROM news_events WHERE id=?',(eid,)).fetchone()[0])
    assert meta['event_kind']=='external_article'
    change=json.loads(database.execute("SELECT payload FROM news_event_history WHERE event_id=? AND action='news_event_meta'",(eid,)).fetchone()[0])
    assert change['requested_event_kind']=='external_company_announcement'
    with pytest.raises(ValueError):
        ob.mutate(database,{'type':'news_event_meta','event_id':eid,'event_kind':'unknown_kind'})

def test_archived_legacy_record_reads_as_external_article(database):
    article(database,'a')
    eid=event(database,'a')
    database.execute('INSERT OR REPLACE INTO news_event_records VALUES(?,?)',(eid,json.dumps(
        {'event_id':eid,'event_kind':'external_company_announcement','members':[{'id':'a','kind':'external_company_announcement'}],'notes':[]})))
    ds,_=ob.build(database,'X',[])
    assert ds[eid]['archived_source'] and ds[eid]['event_kind']=='external_article'
    assert ds[eid]['legacy_event_kind']=='external_company_announcement' and ds[eid]['members'][0]['kind']=='ext'

def test_link_preserves_press_metadata_and_distribution(database):
    article(database,'a');article(database,'b')
    a=event(database,'a');b=event(database,'b')
    ob.mutate(database,{'type':'news_event_meta','event_id':a,'event_kind':'external_article'})
    ob.mutate(database,{'type':'news_event_meta','event_id':b,'event_kind':'company_press_release',
        'pr_distributed_at':'2026-10-06T11:00','primary_source_url':'https://example.org/company'})
    ob.mutate(database,{'type':'news_event_link','event_id':a,'other_id':b,'reason':'원문 확인'})
    ds,_=ob.build(database,'X',[row('a'),row('b')])
    assert ds[a]['event_kind']=='company_press_release'
    assert ds[a]['pr_distributed_at']=='2026-10-06T11:00:00'
    assert ds[a]['identity_status']=='confirmed'
    assert any(x.get('primary_source_url')=='https://example.org/company' for x in ds[a]['classification_sources'])

def test_note_from_site_gets_stored_observation(database):
    # 사이트는 짧은 요청(스냅샷 버전만)을 보내고, 반영할 때 저장된 관측값을 기록에 붙임
    prices(database);article(database,'a')
    details,_=ob.build(database,'X',[row()])
    eid=next(iter(details))
    ob.mutate(database,{'type':'news_event_note','event_id':eid,'body':'AI 답','kind':'ai_analysis','request_id':'r-site','snapshot':{'version':'v9'}})
    saved=json.loads(database.execute("SELECT payload FROM news_event_notes WHERE id='r-site'").fetchone()[0])
    assert saved['snapshot']['version']=='v9'
    assert saved['snapshot']['observation']['intraday']['steps']['30']['own']==pytest.approx(.03)

def test_krx_close_not_after_hours_last_price(database):
    # 네이버 일봉 close = 넥스트레이드 시간외 포함 마지막 가격 → 분석은 거래소 정규장 종가(다음 날 기준가)로
    for d,c,b in [('2026-10-14',12600,12820),('2026-10-15',10900,12620),('2026-10-16',11660,11200)]:
        database.execute('INSERT INTO daily_bars(symbol,date,open,high,low,close,volume,base) VALUES (?,?,?,?,?,?,1,?)',('X',d,c,c,c,c,b))
    for d,c in [('2026-10-14',800),('2026-10-15',760),('2026-10-16',790)]:
        database.execute('INSERT INTO daily_bars(symbol,date,open,high,low,close,volume) VALUES (?,?,?,?,?,?,1)',('KOSDAQ',d,c,c,c,c))
    minute(database,'X','2026-10-16T15:30',11470); minute(database,'X','2026-10-16T19:59',11660)   # 시간외는 1분봉에 없지만 있어도 15:30 이후는 무시
    k = yahoo.krx_closes(database,'X')
    assert k['2026-10-14']==12620 and k['2026-10-15']==11200 and k['2026-10-16']==11470
    assert yahoo.krx_closes(database,'KOSDAQ')['2026-10-15']==760
    f = yahoo.reaction_frame(database,'X','2026-10-15',datetime(2026,10,15,9,0),'late',min_minutes=1)
    assert f['base_own']==12620 and f['base_basis']=='previous_krx_close'
    w = ob.daily_window(database,'X','2026-10-15',1)
    assert w['base_own']==12620 and [p['stock_price'] for p in w['points']]==[12620,11200,11470]


def test_regular_ohlc_ignores_after_hours_and_history_bars(tmp_path, monkeypatch):
    import webserver as ws
    from core import db
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    with db.connect() as conn:
        rows = [('2026-10-30T09:00', 10000, 10150, 9950, 'naver_today'), ('2026-10-30T12:20', 9720, 9720, 9700, 'naver_today'),
                ('2026-10-30T15:30', 9830, 9830, 9830, 'naver_today'), ('2026-10-30T16:12', 10300, 10300, 10300, 'naver_today'),
                ('2026-10-29T09:00', 10640, 10640, 10640, 'naver_history')]
        conn.executemany("INSERT INTO minute_bars(symbol,ts,open,high,low,close,volume,source) VALUES ('000001',?,?,?,?,?,1,?)",
                         [(t, o, h, l, o, s) for t, o, h, l, s in rows])
        assert ws.regular_ohlc(conn, '000001') == {'2026-10-30': (10000, 10150, 9700)}


def test_kis_token_reused_and_probe_line(tmp_path, monkeypatch):
    from datetime import datetime
    from core import db, kis
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    monkeypatch.setenv('KIS_APP_KEY', 'k'); monkeypatch.setenv('KIS_APP_SECRET', 's')
    calls = []
    def fake(method, path, *, headers, params=None, body=None, timeout=10):
        calls.append(path)
        if path == '/oauth2/tokenP':
            return {'access_token': 'SECRETTOK', 'access_token_token_expired': '2099-10-31 09:00:00'}
        assert headers['authorization'] == 'Bearer SECRETTOK'
        if path.endswith('inquire-price'):
            return {'rt_cd': '0', 'output': {'stck_prpr': '9800', 'stck_sdpr': '10170', 'acml_vol': '39255', 'hts_avls': '1147', 'per': '47.12'}}
        if path.endswith('itemchartprice') and 'daily' not in path:
            return {'rt_cd': '0', 'output2': [{'stck_bsop_date': '20261030', 'stck_cntg_hour': '153000', 'stck_prpr': '9830',
                                               'stck_oprc': '9830', 'stck_hgpr': '9830', 'stck_lwpr': '9830', 'cntg_vol': '227'}]}
        if path.endswith('inquire-daily-itemchartprice'):
            return {'rt_cd': '0', 'output2': [{'stck_bsop_date': '20261029', 'stck_clpr': '10150', 'stck_oprc': '10640'},
                                              {'stck_bsop_date': '20261030', 'stck_clpr': '9800', 'stck_oprc': '9800'}]}
        if path.endswith('dailychartprice'):
            return {'rt_cd': '1', 'msg_cd': 'E', 'msg1': '조회 불가'}
        if path.endswith('indexchartprice'):
            return {'rt_cd': '0', 'output2': [{'stck_bsop_date': '20261030', 'bstp_nmix_prpr': '724.38', 'stck_cntg_hour': '153000'}]}
        if path.endswith('inquire-investor'):
            return {'rt_cd': '0', 'output': [{'stck_bsop_date': '20261030', 'prsn_ntby_qty': '4438'}]}
        return {'rt_cd': '1', 'msg_cd': 'X', 'msg1': '없음'}
    monkeypatch.setattr(kis, '_http', fake)
    monkeypatch.setattr(kis, 'GAP', 0)
    line = kis.probe('000001', datetime(2026, 10, 31, 1, 0))
    kis.probe('000001', datetime(2026, 10, 31, 2, 0))
    assert calls.count('/oauth2/tokenP') == 1, '토큰은 다시 받지 않음'
    assert kis.ISSUED[-1:] == ['2099-10-31T09:00'] and not any('SECRETTOK' in x for x in kis.ISSUED)   # 실행 기록용: 만료 시각만
    assert '현재가 9800 기준가 10170' in line and '일봉 최근 2개 2026-10-29~2026-10-30' in line
    assert '당일 1분봉 1개' in line and '실패: 지난 1분봉(7일 전)' in line and 'SECRETTOK' not in line


def test_kis_collection_quote_minutes_daily(tmp_path, monkeypatch):
    import json as _json
    from datetime import datetime
    from core import db, feed, kis, macro
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    monkeypatch.setenv('KIS_APP_KEY', 'k'); monkeypatch.setenv('KIS_APP_SECRET', 's')
    now = datetime(2026, 11, 2, 10, 5)
    monkeypatch.setattr(feed, 'kst_now', lambda: now)
    monkeypatch.setattr(kis, 'quote', lambda code, market='J': {'price': 9900, 'change': 100, 'rate': 1.02, 'open': 9800, 'high': 9950,
        'low': 9780, 'base': 9800, 'volume': 1234, 'value': 12_300_000, 'market_cap_100m': 1159, 'per': 47.6, 'pbr': 1.77})
    monkeypatch.setattr(kis, 'index_quote', lambda no='1001': {'price': 730.1, 'change': 5.7, 'rate': 0.79})
    def minutes(code, hhmm, market='J'):     # 10:04까지 30개씩: 09:35~10:04, 09:05~09:34, 09:00~09:04
        end = datetime(2026, 11, 2, int(hhmm[:2]), int(hhmm[2:4]))
        out = []
        for i in range(30):
            t = end.replace(minute=0) if False else end - __import__('datetime').timedelta(minutes=i)
            if t.strftime('%H%M') < '0900':
                break
            out.append({'ts': t.strftime('%Y-%m-%dT%H:%M'), 'open': 9800, 'high': 9800, 'low': 9800, 'close': 9800 + i, 'volume': 1})
        return sorted(out, key=lambda b: b['ts'])
    monkeypatch.setattr(kis, 'minutes', minutes)
    n = feed.sync_today('000001', now=now)
    with db.connect() as conn:
        first, last, cnt, src = conn.execute("SELECT MIN(ts), MAX(ts), COUNT(*), MIN(source) FROM minute_bars WHERE symbol='000001'").fetchone()
    assert (first, last, cnt, src) == ('2026-11-02T09:00', '2026-11-02T10:04', 65, 'kis') and n == 65
    feed.update_quotes('000001')
    q = _json.loads(db.get_state('quote:000001')['value'])
    assert q['market_status'] == 'OPEN' and q['traded_at'] == '2026-11-02T10:05:00' and q['value_text'] == '0.12억' and q['market_cap'] == 1159e8
    # 장 마감 뒤: 확인된 일봉 종가로 15:30 마감값을 표시.
    db.set_state('regular_close:000001:2026-11-02', _json.dumps({'date': '2026-11-02', 'source': 'kis_regular_minute', 'asof': '2026-11-02T15:30',
        'confirmed_at': '2026-11-02T16:30:00', 'open': 9800, 'high': 9950, 'low': 9780, 'close': 9900, 'volume': 1234, 'base': 9800}))
    db.set_state('regular_close:KOSDAQ:2026-11-02', _json.dumps({'date': '2026-11-02', 'source': 'kis_regular_minute', 'asof': '2026-11-02T15:30',
        'confirmed_at': '2026-11-02T16:30:00', 'open': 730, 'high': 731, 'low': 729, 'close': 730.1, 'volume': 10, 'base': 730.1 / 1.0079}))
    monkeypatch.setattr(feed, '_confirm_closing_minute', lambda *a: None)
    monkeypatch.setattr(macro, '_sync_daily_kis', lambda *a, **kw: 0)
    monkeypatch.setattr(feed, 'kst_now', lambda: datetime(2026, 11, 2, 16, 30))
    feed.update_quotes('000001')
    q = _json.loads(db.get_state('quote:000001')['value'])
    assert q['market_status'] == 'CLOSE' and q['traded_at'] == '2026-11-02T15:30:00'
    assert 'after' not in q                                   # 한투 현재가 = 종가, 거래량 = 정규장 거래량 → 애프터마켓 거래 없음
    # 애프터마켓(16:00~20:00): 정기 수집이 받는 한투 현재가가 종가와 다르거나 거래량이 늘면 그 값 (종가 대비). 20:10 뒤엔 마지막 값 유지
    base_q = kis.quote('000001')
    monkeypatch.setattr(kis, 'quote', lambda code, market='J': {**base_q, 'price': 9950, 'volume': 1354})
    monkeypatch.setattr(feed, 'kst_now', lambda: datetime(2026, 11, 2, 17, 40))
    feed.update_quotes('000001')
    a = _json.loads(db.get_state('quote:000001')['value'])['after']
    assert (a['date'], a['price'], a['change'], a['at'], a['session']) == ('2026-11-02', 9950, 50, '17:40', 'krx_after') and abs(a['rate'] - 50 / 9900) < 1e-12
    monkeypatch.setattr(kis, 'quote', lambda code, market='J': {**base_q, 'price': 9990, 'volume': 1400})
    monkeypatch.setattr(feed, 'kst_now', lambda: datetime(2026, 11, 2, 20, 30))
    feed.update_quotes('000001')
    assert _json.loads(db.get_state('quote:000001')['value'])['after']['price'] == 9950
    assert _json.loads(db.get_state('fund:000001')['value'])['info'] == {'per': 47.6, 'pbr': 1.77}
    assert abs(_json.loads(db.get_state('quote:KOSDAQ')['value'])['change_pct'] - 0.79) < 1e-10
    macro.store_daily_kis('000001', [{'date': '2026-10-29', 'open': 1, 'high': 1, 'low': 1, 'close': 10150, 'volume': 1},
                                     {'date': '2026-10-30', 'open': 1, 'high': 1, 'low': 1, 'close': 9800, 'volume': 1}])
    with db.connect() as conn:
        assert conn.execute("SELECT base FROM daily_bars WHERE symbol='000001' AND date='2026-10-30'").fetchone()[0] == 10150


def test_daily_trade_value_is_stored_and_past_days_filled_once(tmp_path, monkeypatch):
    """일별 표 거래대금: 새 일봉은 저장할 때, 이미 받아 둔 지난 날은 한 번만 다시 물어 거래대금만 채움 (종가는 그대로)."""
    import webserver
    from datetime import datetime
    from core import db, kis, kis_backfill, macro
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    bar = lambda d, v: {'date': d, 'open': 1, 'high': 1, 'low': 1, 'close': 100, 'volume': 1, 'value': v}
    macro.store_daily_kis('000001', [bar('2026-10-30', 200)])
    macro.store_daily_kis(macro.KOSDAQ, [bar('2026-10-30', 7)])        # 지수는 단위가 달라 넣지 않음
    calls = []
    monkeypatch.setattr(kis, 'daily_range', lambda code, s, e, index=False: calls.append(code) or [bar('2026-10-29', 300)])
    with db.connect() as conn:
        conn.execute("INSERT INTO daily_bars(symbol,date,close) VALUES ('000001','2026-10-29',95)")
        assert conn.execute("SELECT value FROM daily_bars WHERE symbol=?", (macro.KOSDAQ,)).fetchone()[0] is None
    kis_backfill._save({'investors': {'n': 1}, 'daily': {'n': 1}, 'kosdaq_daily': {'n': 1}, 'done': '2026-10-30T00:00'})
    now = datetime(2026, 10, 31, 2, 0)
    assert '거래대금 1일' in kis_backfill.run('000001', now, 2)
    assert kis_backfill.run('000001', now, 2) is None and calls == ['000001']
    monkeypatch.setattr(webserver, 'load_settings', lambda: {'symbol': '000001'})
    assert [(d['date'], d['close'], d['value']) for d in webserver.api_daily({})['days']] == [('2026-10-29', 95, 300), ('2026-10-30', 100, 200)]


def test_kis_backfill_replaces_history_in_steps(tmp_path, monkeypatch):
    from datetime import datetime
    from core import db, kis, kis_backfill
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    days = ['2026-10-27', '2026-10-28', '2026-10-29', '2026-10-30']
    monkeypatch.setattr(kis, 'daily_range', lambda code, s, e, index=False: [
        {'date': d, 'open': 1, 'high': 1, 'low': 1, 'close': 100 + i, 'volume': 1} for i, d in enumerate(days)])
    monkeypatch.setattr(kis, 'investors_range', lambda code, s, e: [])
    monkeypatch.setattr(kis, 'full_day_bars', lambda code, d: [] if d == '2026-10-27' else [
        {'ts': d + 'T09:00', 'open': 1, 'high': 2, 'low': 1, 'close': 2, 'volume': 5}])
    with db.connect() as conn:
        conn.execute("INSERT INTO minute_bars(symbol,ts,open,high,low,close,volume,source) VALUES ('000001','2026-10-29T10:00',9,9,9,9,1,'naver_history')")
        conn.execute("INSERT INTO minute_bars(symbol,ts,open,high,low,close,volume,source) VALUES ('000001','2026-10-27T10:00',8,8,8,8,1,'naver_history')")
    now = datetime(2026, 10, 31, 2, 0)
    m1 = kis_backfill.run('000001', now, 2)
    assert '일봉 4일(2026-10-27~2026-10-30)' in m1 and 'KOSDAQ 일봉 4일' in m1 and '1분봉 2일 받음' in m1 and '남은 날 2일' in m1
    m2 = kis_backfill.run('000001', now, 2)
    assert '한투에 없음 1일' in m2 and '다시 받기 끝' in m2 and '2026-10-27~2026-10-27' in m2
    assert kis_backfill.run('000001', now, 2) is None
    with db.connect() as conn:
        rows = dict(conn.execute("SELECT ts, source FROM minute_bars WHERE symbol='000001'").fetchall())
    assert rows['2026-10-29T09:00'] == 'kis_backfill' and '2026-10-29T10:00' not in rows and rows['2026-10-27T10:00'] == 'naver_history'


def _member_out(buys, sells, glob=(5000, 3000)):
    """한투 '주식현재가 회원사' 응답: buys/sells = [(번호, 이름, 수량, 외국계?)] 상위 순."""
    o = {'glob_total_shnu_qty': str(glob[0]), 'glob_total_seln_qty': str(glob[1])}
    for key, xs in (('shnu', buys), ('seln', sells)):
        for i, (no, nm, q, fx) in enumerate(xs, 1):
            o.update({f'{key}_mbcr_no{i}': no, f'{key}_mbcr_name{i}': nm, f'total_{key}_qty{i}': str(q),
                      f'{key}_mbcr_glob_yn_{i}': 'Y' if fx else 'N'})
    return o


def test_kis_brokers_unknown_side_is_not_zero(tmp_path, monkeypatch):
    # 한투 거래원: 매수 상위 5곳은 매수만, 매도 상위 5곳은 매도만 → 모르는 쪽은 0이 아니라 '모름'.
    # 순매수는 아는 만큼만(5위 마지막 수량을 넘지 않는다는 것으로 최소치), 방향도 모르면 순위에서 뺌
    from datetime import datetime
    from core import causes, db, feed, kis
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    monkeypatch.setenv('KIS_APP_KEY', 'k'); monkeypatch.setenv('KIS_APP_SECRET', 's')
    buys = [('1', '키움증권', 9000, False), ('2', '모건스탠리', 6000, True), ('3', '미래에셋', 3000, False), ('4', 'NH투자', 2500, False), ('5', '삼성', 2000, False)]
    sells = [('3', '미래에셋', 8000, False), ('6', '신한', 4000, False), ('7', 'KB', 3500, False), ('8', '한화', 3200, False), ('9', '토스', 3000, False)]
    info = kis.parse_members(_member_out(buys, sells))
    by = {t['name']: t for t in info['traders']}
    assert by['키움증권']['buy'] == 9000 and by['키움증권']['sell'] is None and by['모건스탠리']['foreign']
    assert by['미래에셋']['buy'] == 3000 and by['미래에셋']['sell'] == 8000 and info['foreign_buy'] == 5000
    monkeypatch.setattr(kis, 'members', lambda code, market='J': info)
    feed.snapshot_traders('000001', datetime(2026, 11, 2, 10, 30))
    f = causes._flows('000001', datetime(2026, 11, 2, 9, 0), datetime(2026, 11, 2, 10, 30), 50000)
    tb = {r['name']: r for r in f['top_buyers']}
    # 키움: 매도는 5위(3000주) 밖이라 3000주 미만 → 순매수 최소 6000주
    assert tb['키움증권']['net'] == 6000 and tb['키움증권']['net_is_min'] and tb['키움증권']['sell_state'] == 'hidden'
    # 삼성: 매수 2000 < 매도 5위 3000 → 방향을 모름 → 순위에서 빠짐 (0으로 치지 않음)
    assert '삼성' not in tb and all(r['name'] != '삼성' for r in f['top_sellers'])
    # 미래에셋: 양쪽 다 상위 5위 → 정확한 순매도 −5000
    ts = {r['name']: r for r in f['top_sellers']}
    assert ts['미래에셋']['net'] == -5000 and not ts['미래에셋']['net_is_min']
    # 외국계 합계는 한투가 따로 주는 값 (상위 5곳 합이 아님)
    assert f['foreign_net'] == 2000 and f['foreign_buy'] == 5000
    assert [x['qty'] for x in f['top5']['buy']] == [9000, 6000, 3000, 2500, 2000] and '한국투자증권' in f['source']
    # 구간(10:30→10:40) 증감: 외국계 합계도 같은 두 시각의 차이
    buys2 = [('1', '키움증권', 20000, False)] + buys[1:]
    monkeypatch.setattr(kis, 'members', lambda code, market='J': kis.parse_members(_member_out(buys2, sells, glob=(7000, 3500))))
    feed.snapshot_traders('000001', datetime(2026, 11, 2, 10, 40))
    g = causes._flows('000001', datetime(2026, 11, 2, 10, 30), datetime(2026, 11, 2, 10, 40), 20000)
    assert g['basis'] == '구간' and g['foreign_net'] == 1500
    assert [(r['name'], r['net']) for r in g['top_buyers']] == [('키움증권', 8000)]     # 11000 − 매도 5위 밖(3000 미만)


def test_kis_token_survives_lost_record(tmp_path, monkeypatch):
    # 기록(DB)이 다음 실행에 못 넘어가도(실행 실패 등) 따로 저장한 토큰을 써서 새로 받지 않음
    import cloud_job
    from core import db, kis
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    monkeypatch.setenv('KIS_APP_KEY', 'k'); monkeypatch.setenv('KIS_APP_SECRET', 's'); monkeypatch.setenv('GO_DATA_KEY', 'dk')
    monkeypatch.setattr(cloud_job, 'STATE_DIR', tmp_path / 'state')
    calls = []
    def fake(method, path, **kw):
        calls.append(path)
        return {'access_token': 'TOK1', 'access_token_token_expired': '2099-01-01 09:00:00'}
    monkeypatch.setattr(kis, '_http', fake); monkeypatch.setattr(kis, 'PERSIST', []); monkeypatch.setattr(kis, 'ISSUED', [])
    log = __import__('logging').getLogger('t')
    cloud_job.kis_token_guard(log)                      # 실행 1: 시작하자마자 받고 따로 저장
    assert calls == ['/oauth2/tokenP'] and (tmp_path / 'state' / 'kis_token.enc').exists()
    assert b'TOK1' not in (tmp_path / 'state' / 'kis_token.enc').read_bytes()      # 암호화
    with db.connect() as conn:                            # 실행 1의 기록이 넘어가지 못함
        conn.execute("DELETE FROM system_state WHERE key='kis:token'")
    cloud_job.kis_token_guard(log)                      # 실행 2: 따로 저장한 토큰을 씀
    assert calls == ['/oauth2/tokenP'] and kis.token() == 'TOK1'


def test_kis_timeout_retried_once_and_is_data_source_error(tmp_path, monkeypatch):
    # 한투 응답이 한 번 끊기면(시간 초과) 1초 뒤 한 번 다시. 두 번 끊기면 네이버 오류와 같은 종류로 올려
    # 수집 단계가 처리(실행의 나머지 단계는 계속)
    from core import db, kis, naver
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    monkeypatch.setenv('KIS_APP_KEY', 'k'); monkeypatch.setenv('KIS_APP_SECRET', 's')
    monkeypatch.setattr(kis, 'GAP', 0); monkeypatch.setattr(kis.time, 'sleep', lambda s: None)
    monkeypatch.setattr(kis, 'token', lambda now=None: 'T')
    n = []
    def flaky(path, tr_id, params):
        n.append(1)
        if len(n) == 1:
            raise kis.KisError(f"{path}: URLError: <urlopen error timed out>")
        if len(n) == 3:      # 실제로 나온 한투 500 응답
            raise kis.KisError(f"{path} 500: 조회 처리 중 오류 발생하였습니다. 재 조회 수행 부탁드립니다.")
        return {'output': {'stck_prpr': '1'}}
    monkeypatch.setattr(kis, '_get_once', flaky)
    assert kis._get('/x', 'T', {}) == {'output': {'stck_prpr': '1'}} and len(n) == 2
    assert kis._get('/x', 'T', {}) == {'output': {'stck_prpr': '1'}} and len(n) == 4
    monkeypatch.setattr(kis, '_get_once', lambda *a: (_ for _ in ()).throw(kis.KisError('/x: URLError: timed out')))
    try:
        kis._get('/x', 'T', {})
        assert False
    except naver.DataSourceError:
        pass


def test_kis_backfill_pauses_on_session_full(tmp_path, monkeypatch):
    # 한투 'OPSQ1002 SESSION FULL'(접속 자리 꽉 참)이면 다시 받기를 6시간 쉼 (시세 수집 몫을 남김)
    from datetime import datetime
    from core import db, kis, kis_backfill
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    kis_backfill._save({'investors': {'n': 1}, 'daily': {'n': 1}, 'daily_value': 1, 'kosdaq_daily': {'n': 1}})
    with db.connect() as conn:
        conn.execute("INSERT INTO daily_bars(symbol,date,open,high,low,close,volume) VALUES ('X','2026-10-29',1,1,1,1,1)")
    calls = []
    def full(code, d):
        calls.append(d)
        raise kis.KisError('FHKST03010230: OPSQ1002 SESSION FULL')
    monkeypatch.setattr(kis, 'full_day_bars', full)
    msg = kis_backfill.run('X', datetime(2026, 10, 31, 9, 54), 40)
    assert 'SESSION FULL' in msg and '10-31 15:54까지 쉼' in msg and calls == ['2026-10-29']
    assert kis_backfill.run('X', datetime(2026, 10, 31, 12, 0), 40) is None and len(calls) == 1     # 쉬는 중엔 부르지 않음
    kis_backfill.run('X', datetime(2026, 10, 31, 16, 0), 40)
    assert len(calls) == 2                                                                         # 6시간 뒤 다시


def test_relay_deploy_once_and_token_push(tmp_path, monkeypatch):
    # 실시간 중계: 처음 한 번 올리고(9443 포트 설정·한투 열쇠는 비밀값), 바뀐 게 없으면 Cloudflare를 부르지 않음.
    # 토큰은 GitHub 실행이 받은 것을 KV에 넣기만 (바뀌었을 때만), 사이트에는 주소와 들어가는 값만
    import json as _json
    from core import db, relay
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    for k, v in (('CLOUDFLARE_API_TOKEN', 'cf'), ('CLOUDFLARE_ACCOUNT_ID', 'acc'), ('KIS_APP_KEY', 'APPKEY1'),
                 ('KIS_APP_SECRET', 'APPSECRET1'), ('GITHUB_REPOSITORY', 'Owner/go-monitor')):
        monkeypatch.setenv(k, v)
    calls = []
    def fake(method, path, token, body=None, raw=None, ctype=None, timeout=60):
        calls.append((method, path, body, raw))
        if path.endswith('/storage/kv/namespaces?per_page=100'):
            return []
        if method == 'POST' and path.endswith('/storage/kv/namespaces'):
            return {'id': 'ns1'}
        if path.endswith('/workers/subdomain') and method == 'GET':
            return {'subdomain': 'owner'}
        return None
    monkeypatch.setattr(relay, '_call', fake)
    info = relay.ensure('000001')
    assert info['url'] == 'https://go-relay.owner.workers.dev' and len(info['auth']) > 30
    up = next(c for c in calls if c[0] == 'PUT' and c[1].endswith('/workers/scripts/go-relay'))
    meta = _json.loads(up[3].split(b'\r\n\r\n', 1)[1].split(b'\r\n--', 1)[0])
    assert meta['compatibility_flags'] == ['allow_custom_ports']
    sec = {b['name']: b for b in meta['bindings']}
    assert sec['KIS_APP_KEY']['type'] == 'secret_text' and sec['AUTH']['text'] == info['auth']
    assert sec['ORIGIN']['text'] == 'https://owner.github.io' and sec['KV']['namespace_id'] == 'ns1'
    n = len(calls)
    assert relay.ensure('000001')['url'] == info['url'] and len(calls) == n        # 바뀐 게 없으면 다시 올리지 않음
    tok = {'token': 'TOKX', 'expires': '2026-11-02T09:00:00'}
    assert relay.push_token(tok) and not relay.push_token(tok)                     # 같은 토큰은 한 번만
    put = [c for c in calls if c[1].endswith('/values/kis_token')]
    val = put[0][3].decode().split('name="value"\r\n\r\n', 1)[1].split('\r\n', 1)[0]
    assert len(put) == 1 and _json.loads(val) == {'token': 'TOKX', 'exp_ms': 1793577600000}
    assert relay.public_info() == {'url': info['url'], 'auth': info['auth']}      # 사이트에는 이것만
    # 다시 올리면(코드가 바뀜) 바로 다음 실행에서 새 중계를 점검해야 함 (6시간을 기다리지 않음)
    db.set_state('relay:checked_at', '2026-10-31T13:33')
    monkeypatch.setattr(relay.WORKER_JS.__class__, 'read_text', lambda self, enc='utf-8': 'changed worker')
    relay.ensure('000001')
    assert not (db.get_state('relay:checked_at') or {}).get('value')


def test_relay_check_reports_live_quote_or_error(tmp_path, monkeypatch):
    # 실행이 중계를 실제로 한 번 불러 봄: 정상이면 요약 한 줄, 토큰 없음 등은 이유와 함께 실패
    import io, json as _json, urllib.error, urllib.request
    from core import db, relay
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    db.set_state('relay:info', _json.dumps({'url': 'https://go-relay.o.workers.dev', 'auth': 'A', 'ns': 'n', 'fp': 'f'}))
    seen = []
    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def ok(req, timeout=0):
        seen.append((req.full_url, req.get_header('X-go-auth')))
        return Resp(_json.dumps({'at': '2026-10-31T12:00', 'quote': {'price': 9800}, 'kosdaq': {'price': 724.38}, 'bars': [{}] * 30}).encode())
    monkeypatch.setattr(urllib.request, 'urlopen', ok)
    assert relay.check() == '현재가 9,800원 · KOSDAQ 724.38 · 1분봉 30개 (2026-10-31T12:00 기준)'
    assert seen == [('https://go-relay.o.workers.dev/live', 'A')]
    monkeypatch.setattr(urllib.request, 'urlopen', lambda *a, **k: Resp(_json.dumps({'session': 'overtime', 'at': '2026-10-31T17:40', 'after': {'price': 9950, 'volume': 120}}).encode()))
    assert relay.check() == '애프터마켓 9,950원 (2026-10-31T17:40 조회)'
    monkeypatch.setattr(urllib.request, 'urlopen', lambda *a, **k: Resp(_json.dumps({'session': 'overtime', 'at': '2026-10-31T17:40', 'after': None}).encode()))
    assert '시세 미확인' in relay.check()
    def no_token(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 503, 'x', {}, io.BytesIO(b'{"error":"token"}'))
    monkeypatch.setattr(urllib.request, 'urlopen', no_token)
    try:
        relay.check(); assert False
    except RuntimeError as e:
        assert str(e) == '중계 응답 503 token'


def test_kis_members_output_as_list(monkeypatch):
    # 장중 한투가 회원사 응답의 output을 목록([{...}])으로 줌 → 'list' object has no attribute 'get'로 거래원 수집이 실패하던 문제
    from core import kis
    buys = [('1', '키움증권', 9000, False)]
    sells = [('3', '미래에셋', 8000, False)]
    monkeypatch.setattr(kis, '_get', lambda *a, **k: {'rt_cd': '0', 'output': [_member_out(buys, sells)]})
    info = kis.members('000001')
    assert {t['name'] for t in info['traders']} == {'키움증권', '미래에셋'} and info['foreign_buy'] == 5000


def test_after_market_report_once_a_day_without_kis(tmp_path, monkeypatch):
    # 애프터마켓이 끝난 뒤(20:11~) 하루 한 번: 정기 수집이 저장한 결과만 읽어 실행 기록에 (한투 호출 없음)
    import json as _json
    from datetime import datetime
    import cloud_job
    from core import db, feed, kis
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    monkeypatch.setattr(kis, '_get', lambda *a, **k: (_ for _ in ()).throw(AssertionError('한투를 부르면 안 됨')))
    notes = []
    monkeypatch.setattr(cloud_job, 'annotate', lambda kind, msg: notes.append(msg))
    monkeypatch.setattr(feed, 'kst_now', lambda: datetime(2026, 11, 5, 20, 0))
    cloud_job.overtime_report('000001')
    assert notes == []                                                     # 20:10 전엔 아직
    monkeypatch.setattr(feed, 'kst_now', lambda: datetime(2026, 11, 5, 20, 20))
    db.set_state('after_status:000001', _json.dumps({'date': '2026-11-05', 'queried_at': '2026-11-05T20:05:10', 'state': 'unavailable'}))
    cloud_job.overtime_report('000001'); cloud_job.overtime_report('000001')
    assert notes == ['애프터마켓(2026-11-05): 거래 없음(한투 현재가 = 종가) · 마지막 확인 20:05']
    monkeypatch.setattr(feed, 'kst_now', lambda: datetime(2026, 11, 6, 20, 20))
    db.set_state('after:000001', _json.dumps({'date': '2026-11-06', 'price': 9190, 'volume': 1008, 'at': '20:00', 'source': 'kis'}))
    cloud_job.overtime_report('000001')
    assert notes[-1] == '애프터마켓(2026-11-06): 마지막 9,190원 (20:00 기준)'


def test_after_market_history_from_naver_close(tmp_path, monkeypatch):
    # 지난 애프터마켓: 네이버 일별 종가(애프터마켓 마지막 체결 포함) ≠ 한투 정규장 종가인 날만 (애프터마켓이 생긴 2026-09-14부터).
    # 처음 한 번 + 평일 20:11 뒤 하루 한 번만 네이버에 묻고, 한투는 부르지 않음.
    import json as _json
    from datetime import datetime
    import webserver
    from core import db, feed, kis, macro
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    monkeypatch.setattr(kis, '_get', lambda *a, **k: (_ for _ in ()).throw(AssertionError('한투를 부르면 안 됨')))
    monkeypatch.setattr(webserver, 'load_settings', lambda: {'symbol': '000001'})
    with db.connect() as conn:
        conn.executemany("INSERT INTO daily_bars(symbol,date,open,high,low,close,volume) VALUES('000001',?,1,1,1,?,100)",
                         [('2026-09-11', 9000), ('2026-11-04', 9990), ('2026-11-05', 9140), ('2026-11-06', 8380)])
    calls = []
    naver_rows = [{'date': '2026-11-06', 'close': 8770, 'volume': 52003}, {'date': '2026-11-05', 'close': 9190, 'volume': 66355},
                  {'date': '2026-11-04', 'close': 9990, 'volume': 31311}, {'date': '2026-09-11', 'close': 9100, 'volume': 10}]
    monkeypatch.setattr(macro, 'fetch_naver_prices', lambda code, pages=1: calls.append(code) or naver_rows)
    monkeypatch.setattr(feed, 'kst_now', lambda: datetime(2026, 11, 8, 10, 0))     # 일요일: 처음 한 번은 바로
    feed.after_history('000001'); feed.after_history('000001')
    assert calls == ['000001']
    days = {d['date']: d.get('after') for d in webserver.api_daily({})['days']}
    assert days['2026-11-06'] == {'price': 8770, 'volume': 52003}
    assert days['2026-11-05'] == {'price': 9190, 'volume': 66355}
    assert days['2026-11-04'] is None and days['2026-09-11'] is None          # 같은 값 · 애프터마켓 전
    monkeypatch.setattr(feed, 'kst_now', lambda: datetime(2026, 11, 9, 20, 0))      # 월요일 20:10 전엔 아직
    feed.after_history('000001')
    assert calls == ['000001']
    monkeypatch.setattr(feed, 'kst_now', lambda: datetime(2026, 11, 9, 20, 20))
    feed.after_history('000001')
    assert calls == ['000001', '000001']


def test_after_market_kis_record_wins_over_naver(tmp_path, monkeypatch):
    # 그날 한투로 직접 받은 애프터마켓 값은 다음 날에도 한투 값으로 (네이버는 한투 기록이 없는 지난 날만 채움)
    from datetime import datetime
    import webserver
    from core import db, feed, macro
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    monkeypatch.setattr(webserver, 'load_settings', lambda: {'symbol': '000001'})
    with db.connect() as conn:
        conn.executemany("INSERT INTO daily_bars(symbol,date,open,high,low,close,volume) VALUES('000001',?,1,1,1,?,100)",
                         [('2026-11-06', 8380), ('2026-11-09', 8000)])
    feed._kis_after('000001', datetime(2026, 11, 9, 19, 40), True, dict(close=8000, volume=100), dict(price=8100, volume=150))
    monkeypatch.setattr(macro, 'fetch_naver_prices', lambda code, pages=1: [
        {'date': '2026-11-09', 'close': 8090, 'volume': 160}, {'date': '2026-11-06', 'close': 8770, 'volume': 52003}])
    monkeypatch.setattr(feed, 'kst_now', lambda: datetime(2026, 11, 9, 20, 20))
    feed.after_history('000001')
    days = {d['date']: d.get('after') for d in webserver.api_daily({})['days']}
    assert (days['2026-11-09']['price'], days['2026-11-09']['source'], days['2026-11-09']['at']) == (8100, 'kis', '19:40')
    assert days['2026-11-06'] == {'price': 8770, 'volume': 52003}


def test_kis_backfill_investors_history(tmp_path, monkeypatch):
    # 외국인·기관·개인 지난 기록도 한투로 (종목별 투자자매매동향(일별)). 한투가 주지 않는 날은 네이버 기록 그대로.
    # 일봉·1분봉 다시 받기가 이미 끝났어도 이 단계는 한 번 함.
    import json as _json
    from datetime import datetime
    from core import db, kis, kis_backfill
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    db.set_state('kis:backfill', _json.dumps({'done': '2026-10-01T03:00', 'daily': {'n': 1}, 'daily_value': 1, 'inv_detail': '20261110', 'kosdaq_daily': {'n': 1}}))
    with db.connect() as conn:
        conn.executemany("INSERT INTO investor_daily(symbol,bizdate,foreign_net,organ_net,individual_net) VALUES ('000001',?,?,?,?)",
                         [('20260102', 1, 1, 1), ('20261030', 2, 2, 2)])
    calls = []
    monkeypatch.setattr(kis, 'investors_range', lambda code, s, e: calls.append((s, e)) or [
        {'date': '20261030', 'foreign': -10, 'organ': 5, 'individual': 5}, {'date': '20261029', 'foreign': 3, 'organ': 0, 'individual': -3}])
    m = kis_backfill.run('000001', datetime(2026, 11, 10, 16, 0), 40)
    assert calls == [('2020-01-01', '2026-11-10')]
    assert '투자자 2일(2026-10-29~2026-10-30)' in m and '2026-10-01' in m
    assert kis_backfill.run('000001', datetime(2026, 11, 10, 16, 0), 40) is None and len(calls) == 1
    with db.connect() as conn:
        got = {r[0]: r[1:] for r in conn.execute("SELECT bizdate, foreign_net, organ_net, individual_net FROM investor_daily")}
    assert got == {'20260102': (1, 1, 1), '20261030': (-10, 5, 5), '20261029': (3, 0, -3)}


def test_kis_investors_range_pages_back(monkeypatch):
    from core import kis
    pages = {'20261110': ['20261110', '20261109'], '20261108': ['20261106', '20261105'], '20261104': ['20200102']}
    seen = []
    def fake(path, tr, params):
        seen.append((tr, params['FID_INPUT_DATE_1']))
        return {'output2': [{'stck_bsop_date': d, 'frgn_ntby_qty': '1', 'orgn_ntby_qty': '-2', 'prsn_ntby_qty': '1'}
                            for d in pages.get(params['FID_INPUT_DATE_1'], [])]}
    monkeypatch.setattr(kis, '_get', fake)
    rows = kis.investors_range('000001', '2026-11-01', '2026-11-10')
    assert [r['date'] for r in rows] == ['20261105', '20261106', '20261109', '20261110']
    assert {k: rows[0][k] for k in ('date', 'foreign', 'organ', 'individual', 'detail')} == {
        'date': '20261105', 'foreign': 1, 'organ': -2, 'individual': 1, 'detail': None}
    assert seen == [('FHPTJ04160001', '20261110'), ('FHPTJ04160001', '20261108'), ('FHPTJ04160001', '20261104')]


def test_day_extra_short_credit_program_hold(tmp_path, monkeypatch):
    # 공매도·신용잔고·프로그램·외국인 보유 비율: 장 마감 뒤에만, 처음엔 지난 날 전부 거슬러, 다음엔 새 날만. 하나가 실패해도 나머지는 받음
    from datetime import datetime
    import webserver
    from core import db, kis, kis_backfill, naver
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    calls, fail = [], [False]
    def fake(path, tr, p):
        name = path.rsplit('/', 1)[1]; calls.append((name, p['FID_INPUT_DATE_1'], p.get('FID_INPUT_DATE_2')))
        if name == 'daily-short-sale':
            if fail[0]:
                raise kis.KisError('x')
            return {'output2': [{'stck_bsop_date': d, 'ssts_cntg_qty': '80', 'ssts_vol_rlim': '3.40', 'avrg_prc': '10100'}
                                for d in ('20261110', '20261109') if d <= p['FID_INPUT_DATE_2']]}
        if name == 'daily-credit-balance':          # 결제일로 거슬러 가고 매매일로 저장
            return {'output': [{'deal_date': d, 'stlm_date': e, 'whol_loan_rmnd_stcn': n, 'whol_loan_rmnd_rate': '2.14'}
                               for d, e, n in (('20261109', '20261111', '500'), ('20261106', '20261110', '600')) if e <= p['FID_INPUT_DATE_1']]}
        return {'output': [{'stck_bsop_date': d, 'whol_smtn_shnu_vol': '45', 'whol_smtn_seln_vol': '30'}
                           for d in ('20261110', '20261109') if d <= p['FID_INPUT_DATE_1']]}
    monkeypatch.setattr(kis, '_get', fake)
    monkeypatch.setattr(naver, '_json', lambda url, *a: [{'bizdate': d, 'foreignerHoldRatio': '4.35%'} for d in ('20261110', '20261109')]
                        if 'bizdate=' not in url else [])
    with db.connect() as conn:
        for d in ('2026-11-06', '2026-11-09', '2026-11-10'):
            conn.execute("INSERT INTO daily_bars(symbol,date,close) VALUES ('000001',?,10000)", (d,))
    st = {'investors': {'n': 1}, 'daily': {'n': 1}, 'daily_value': 1, 'kosdaq_daily': {'n': 1}, 'done': '2026-10-30T00:00'}
    kis_backfill._save(dict(st))
    assert kis_backfill.run('000001', datetime(2026, 11, 10, 15, 30), 2) is None and calls == []
    fail[0] = True
    m = kis_backfill.run('000001', datetime(2026, 11, 10, 15, 50), 2)
    assert '공매도 실패' in m and '신용잔고 1일' in m and '프로그램 2일' in m and '외국인 보유 2일' in m
    fail[0] = False; calls.clear()
    assert kis_backfill.run('000001', datetime(2026, 11, 10, 16, 30), 2) is None and calls == []      # 한 시간 안에는 다시 묻지 않음
    assert '공매도 2일' in kis_backfill.run('000001', datetime(2026, 11, 10, 16, 55), 2)
    assert {c[0] for c in calls} == {'daily-short-sale'}         # 늦게 나오는 신용잔고는 하루 한 번만
    monkeypatch.setattr(webserver, 'load_settings', lambda: {'symbol': '000001'})
    x = {d['date']: d['extra'] for d in webserver.api_daily({})['days']}
    assert x['2026-11-10'] == {'short': [80, 3.4, 10100], 'program': [45, 30], 'hold': [4.35]}
    assert x['2026-11-06'] == {'credit': [600, 2.14]}


def test_investor_buy_sell_detail(tmp_path, monkeypatch):
    # 투자자별 매수량·매도량·금액: 장 마감 뒤 하루 한 번 (한투 호출 1번), 순매수를 다시 받아도 지워지지 않음
    from datetime import datetime
    import webserver
    from core import db, feed, kis, kis_backfill
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    calls = []
    def fake(path, tr, params):
        calls.append(params['FID_INPUT_DATE_1'])
        if params['FID_INPUT_DATE_1'] < '20261109':
            return {'output2': []}
        return {'output2': [{'stck_bsop_date': d, 'stck_clpr': '10000', 'acml_vol': '100', 'frgn_ntby_qty': '20', 'orgn_ntby_qty': '0', 'prsn_ntby_qty': '-20',
                             'frgn_shnu_vol': '30', 'frgn_seln_vol': '10', 'frgn_shnu_tr_pbmn': '3', 'frgn_seln_tr_pbmn': '1',
                             'fund_shnu_vol': '5', 'fund_seln_vol': '5', 'prsn_shnu_vol': '65', 'prsn_seln_vol': '85',
                             'orgn_shnu_vol': '5', 'orgn_seln_vol': '5'} for d in ('20261110', '20261109') if d <= params['FID_INPUT_DATE_1']]}
    monkeypatch.setattr(kis_backfill, '_day_extra', lambda *a: None)
    monkeypatch.setattr(kis, '_get', fake)
    monkeypatch.setattr(kis, 'enabled', lambda: True)
    monkeypatch.setattr(kis, 'investors', lambda code: [{'date': d, 'foreign': 20, 'organ': 0, 'individual': -20} for d in ('20261109', '20261110')])
    feed.sync_investor('000001')
    with db.connect() as conn:
        conn.execute("INSERT INTO daily_bars(symbol,date,close) VALUES ('000001','2026-11-10',10000)")
    kis_backfill._save({'investors': {'n': 1}, 'daily': {'n': 1}, 'daily_value': 1, 'kosdaq_daily': {'n': 1}, 'done': '2026-10-30T00:00'})
    assert kis_backfill.run('000001', datetime(2026, 11, 10, 15, 30), 2) is None and calls == []
    m = kis_backfill.run('000001', datetime(2026, 11, 10, 15, 50), 2)
    assert '투자자별 매수·매도 2일' in m and '매수 합계÷거래량 1.00' in m
    n = len(calls)
    assert kis_backfill.run('000001', datetime(2026, 11, 10, 16, 5), 2) is None and len(calls) == n
    feed.sync_investor('000001')
    monkeypatch.setattr(webserver, 'load_settings', lambda: {'symbol': '000001'})
    x = webserver.api_daily({})['days'][0]
    assert x['foreign'] == 20 and x['inv']['frgn'] == [30, 10, 3, 1] and x['inv']['fund'][:2] == [5, 5] and 'bank' not in x['inv']
    # 한투가 아직 안 주는 날은 한 시간에 한 번만 다시 물음
    monkeypatch.setattr(kis, 'investors', lambda code: [{'date': '20261111', 'foreign': 1, 'organ': 0, 'individual': -1}])
    monkeypatch.setattr(kis, 'investors_range', lambda code, s, e: calls.append(s) or [])
    feed.sync_investor('000001'); n = len(calls)
    for h, mi in ((15, 50), (16, 4), (16, 30)):
        kis_backfill.run('000001', datetime(2026, 11, 11, h, mi), 2)
    assert len(calls) == n + 1 and calls[-1] == '2026-11-03'
    kis_backfill.run('000001', datetime(2026, 11, 11, 16, 55), 2)
    assert len(calls) == n + 2


def test_kis_investors_history_only_after_1540(tmp_path, monkeypatch):
    # 한투 '종목별 투자자매매동향(일별)'은 00:00~15:40에 'OPSQ2001 TIME LIMIT'로 거절 → 그 시간엔 묻지 않음
    import json as _json
    from datetime import datetime
    from core import db, kis, kis_backfill
    monkeypatch.setattr(db, 'DATA_DIR', tmp_path); monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'monitor.db'); db.init_db()
    db.set_state('kis:backfill', _json.dumps({'done': '2026-10-01T03:00'}))
    calls = []
    monkeypatch.setattr(kis, 'investors_range', lambda code, s, e: calls.append(e) or [])
    assert kis_backfill.run('000001', datetime(2026, 11, 10, 11, 54), 4) is None and calls == []
    assert kis_backfill.run('000001', datetime(2026, 11, 10, 15, 39), 4) is None and calls == []
    assert '투자자 0일' in kis_backfill.run('000001', datetime(2026, 11, 10, 15, 45), 40) and calls == ['2026-11-10']

def test_google_placeholder_time_of_a_merged_article_is_not_the_first_public_time(database):
    # 묶인 기사 중 구글 뉴스가 16:00으로 적은 것은 최초 공개 시각으로 쓰지 않음 (주가 반응을 엉뚱한 때부터 재게 됨)
    article(database,'a');article(database,'g')
    database.execute("UPDATE articles SET ts='2026-10-05T16:00',source='google',time_from=NULL,story_with='a' WHERE id='g'")
    database.execute("UPDATE articles SET ts='2026-10-06T09:02',source='naver' WHERE id='a'")
    ds,_=ob.build(database,'X',[row('a',ts='2026-10-06T09:02')])
    d=ds[event(database,'a')]
    assert {m['id'] for m in d['members']}=={'a','g'} and d['first_public_at']=='2026-10-06T09:02'
