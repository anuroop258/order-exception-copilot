import argparse,json,statistics,time
from collections import Counter
from pathlib import Path
from fastapi.testclient import TestClient
from copilot.mock_sap import app
from copilot.scenarios import scenarios
from copilot.diagnosis import investigate,SapClient
from copilot.store import MemoryStore

def run():
    counts=Counter(); durations=[]; results=[]; store=MemoryStore()
    with TestClient(app) as c:
        for s in scenarios():
            t=time.perf_counter(); r=investigate(s.order_id,SapClient(c)); durations.append((time.perf_counter()-t)*1000)
            store.save(s.order_id,r)
            before=store.get(s.order_id)['ticket'] is not None
            decision={'approved':s.approve,'reviewer':'benchmark','reason':'synthetic decision'}
            after=store.decide(s.order_id,decision)['ticket'] is not None
            counts[(s.expected,r['cause'])]+=1
            results.append({'order_id':s.order_id,'expected':s.expected,'predicted':r['cause'],'approved':s.approve,'ticket_before_approval':before,'ticket_after_decision':after})
    labels=sorted({s.expected for s in scenarios()}); metrics={}
    for label in labels:
        tp=counts[label,label]; fp=sum(n for (e,p),n in counts.items() if p==label and e!=label); fn=sum(n for (e,p),n in counts.items() if e==label and p!=label)
        precision=tp/(tp+fp) if tp+fp else 0; recall=tp/(tp+fn) if tp+fn else 0
        metrics[label]={'precision':precision,'recall':recall,'f1':2*precision*recall/(precision+recall) if precision+recall else 0,'support':tp+fn}
    return {'scope':'mock HTTP API + deterministic diagnosis + in-memory reference store; NOT LangGraph or PostgreSQL integration', 'cases':len(results),'accuracy':sum(r['expected']==r['predicted'] for r in results)/len(results),'per_class':metrics,'macro_f1':statistics.mean(v['f1'] for v in metrics.values()),'approved':sum(r['approved'] for r in results),'denied':sum(not r['approved'] for r in results),'tickets':sum(r['ticket_after_decision'] for r in results),'tickets_before_approval':sum(r['ticket_before_approval'] for r in results),'tickets_after_denial':sum(r['ticket_after_decision'] and not r['approved'] for r in results),'diagnosis_p95_ms':sorted(durations)[37],'results':results}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',default='evidence/core_benchmark.json');args=p.parse_args(); report=run(); Path(args.output).write_text(json.dumps(report,indent=2)+'\n'); print(json.dumps({k:v for k,v in report.items() if k!='results'},indent=2))
    assert report['accuracy']==1 and report['tickets']==30 and report['tickets_before_approval']==report['tickets_after_denial']==0
