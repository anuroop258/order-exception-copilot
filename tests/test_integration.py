import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from copilot.mock_sap import app as sap_app
from copilot.diagnosis import SapClient
from copilot.store import PostgresStore, MemoryStore
from copilot.scenarios import scenarios
from copilot.workflow import build_graph,Copilot
from copilot.api import create_app

@pytest.fixture
def graph_service():
    pytest.importorskip('langgraph')
    from langgraph.checkpoint.memory import InMemorySaver
    with TestClient(sap_app) as c:
        store=MemoryStore()
        yield Copilot(store,build_graph(store,SapClient(c),InMemorySaver()))

@pytest.mark.parametrize('s',scenarios(),ids=lambda s:s.order_id)
def test_real_graph_and_api(graph_service,s):
    with TestClient(create_app(graph_service,'test-secret')) as c:
        r=c.post('/cases',json={'order_id':s.order_id}); assert r.status_code==201
        initial=r.json(); assert initial['report']['cause']==s.expected
        assert initial['status']=='AWAITING_APPROVAL' and initial['ticket'] is None
        url='/cases/'+initial['case_id']+'/review'
        decision={'approved':s.approve,'reviewer':'qa','reason':'fixture'}
        assert c.post(url,json=decision).status_code==403
        assert c.get('/cases/'+initial['case_id']).json()['ticket'] is None
        headers={'X-Reviewer-Key':'test-secret'}
        r=c.post(url,json=decision,headers=headers); assert r.status_code==200,r.text
        assert bool(r.json()['ticket']) is s.approve
        assert c.post(url,json=decision,headers=headers).json()==r.json()
        assert c.post(url,json={**decision,'approved':not s.approve},headers=headers).status_code==409

@pytest.fixture
def postgres():
    pytest.importorskip('psycopg'); pytest.importorskip('langgraph.checkpoint.postgres')
    dsn=os.getenv('TEST_DATABASE_URL')
    if not dsn: pytest.skip('TEST_DATABASE_URL not provided')
    store=PostgresStore(dsn);store.setup()
    return store

def test_postgres_restart_all_40(postgres):
    from langgraph.checkpoint.postgres import PostgresSaver
    pending=[]
    with TestClient(sap_app) as c, PostgresSaver.from_conn_string(postgres.dsn) as saver:
        saver.setup(); service=Copilot(postgres,build_graph(postgres,SapClient(c),saver))
        for s in scenarios():
            r=service.start(s.order_id)
            assert r['ticket'] is None and r['report']['cause']==s.expected
            pending.append((s,r['case_id']))
    # New saver connection and graph simulate a process restart.
    with TestClient(sap_app) as c, PostgresSaver.from_conn_string(postgres.dsn) as saver:
        service=Copilot(postgres,build_graph(postgres,SapClient(c),saver))
        for s,case_id in pending:
            d={'approved':s.approve,'reviewer':'qa','reason':'restart'}
            r=service.review(case_id,d)
            assert bool(r['ticket']) is s.approve
            assert service.review(case_id,d)==r
    assert sum(postgres.get(i)['ticket'] is not None for _,i in pending)==30

def test_database_rejects_unapproved_insert(postgres):
    import psycopg
    from psycopg.types.json import Jsonb
    case_id=str(uuid4()); postgres.save(case_id,{'draft':{'title':'x'}})
    for denied in (False,True):
        if denied: postgres.decide(case_id,{'approved':False,'reviewer':'qa','reason':'deny'})
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            with postgres.connect() as conn:
                conn.execute('INSERT INTO support_tickets(ticket_id,case_id,draft) VALUES (%s,%s,%s)',(uuid4(),case_id,Jsonb({})))

def test_concurrent_approval(postgres):
    case_id=str(uuid4());postgres.save(case_id,{'draft':{'title':'x'}})
    d={'approved':True,'reviewer':'qa','reason':'approve'}
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(lambda _:postgres.decide(case_id,d),range(8)))
    assert len({r['ticket']['ticket_id'] for r in results})==1
