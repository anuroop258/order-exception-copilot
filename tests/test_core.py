import httpx
import pytest
from fastapi.testclient import TestClient
from copilot.mock_sap import app
from copilot.scenarios import scenarios
from copilot.diagnosis import SapClient,investigate
from copilot.store import MemoryStore,Conflict,NotFound
from copilot.api import Investigation,Review
from pydantic import ValidationError

@pytest.mark.parametrize('s',scenarios(),ids=lambda s:s.order_id)
def test_synthetic_case(s):
    # Real mock HTTP endpoints + diagnosis + reference approval transaction.
    with TestClient(app) as client:
        report=investigate(s.order_id,SapClient(client))
    assert report['cause']==s.expected
    assert report['draft']['description']==report['explanation']
    assert all('source' in e and 'status' in e for e in report['evidence'])
    store=MemoryStore(); store.save(s.order_id,report)
    assert store.get(s.order_id)['ticket'] is None
    decision={'approved':s.approve,'reviewer':'tester','reason':'fixture decision'}
    result=store.decide(s.order_id,decision)
    assert bool(result['ticket']) is s.approve
    assert store.decide(s.order_id,decision)==result
    with pytest.raises(Conflict): store.decide(s.order_id,{**decision,'approved':not s.approve})
    assert len(store.tickets)==int(s.approve)

@pytest.mark.parametrize('status',[401,403,408,429,500,502,503,504])
def test_source_error(status):
    with httpx.Client(base_url='http://mock',transport=httpx.MockTransport(lambda _:httpx.Response(status))) as c:
        report=investigate('SO-X',SapClient(c))
    assert report['cause']=='API_UNAVAILABLE'
    assert report['evidence'][0]['attempts']==(2 if status in (408,429) or status>=500 else 1)

@pytest.mark.parametrize('payload',[{}, {'order_id':'other','sku':'A','requested_qty':3}, {'order_id':'SO-X','sku':'A','requested_qty':-1}, {'order_id':'SO-X','sku':'A','requested_qty':'5'}, {'order_id':'SO-X','sku':'../x','requested_qty':3}])
def test_invalid_source(payload):
    with httpx.Client(base_url='http://mock',transport=httpx.MockTransport(lambda _:httpx.Response(200,json=payload))) as c:
        assert investigate('SO-X',SapClient(c))['cause']=='API_UNAVAILABLE'

def test_network_failure():
    def fail(r): raise httpx.ReadTimeout('timeout',request=r)
    with httpx.Client(base_url='http://mock',transport=httpx.MockTransport(fail)) as c:
        result=investigate('SO-X',SapClient(c))
    assert result['cause']=='API_UNAVAILABLE' and result['evidence'][0]['attempts']==2

@pytest.mark.parametrize('available',[10,11,100])
def test_healthy(available):
    def respond(r):
        return httpx.Response(200,json={'order_id':'SO-X','sku':'A','requested_qty':10} if '/orders/' in r.url.path else {'sku':'A','available_qty':available})
    with httpx.Client(base_url='http://mock',transport=httpx.MockTransport(respond)) as c:
        report=investigate('SO-X',SapClient(c))
    assert report['cause']=='NO_EXCEPTION' and report['draft'] is None
    store=MemoryStore();store.save('x',report)
    with pytest.raises(Conflict): store.decide('x',{'approved':True,'reviewer':'r','reason':'r'})

@pytest.mark.parametrize('bad',['yes',1,None,[],{}])
def test_strict_approval(bad):
    with pytest.raises(ValidationError): Review(approved=bad,reviewer='r',reason='r')

@pytest.mark.parametrize('order_id',['','../../a','a b'])
def test_bad_order_id(order_id):
    with pytest.raises(ValidationError): Investigation(order_id=order_id)

def test_blank_reason():
    with pytest.raises(ValidationError): Review(approved=True,reviewer='r',reason=' ')

def test_unknown_case():
    with pytest.raises(NotFound): MemoryStore().get('missing')

def test_unknown_order():
    with TestClient(app) as c: assert investigate('MISSING',SapClient(c))['cause']=='MISSING_RECORD'
