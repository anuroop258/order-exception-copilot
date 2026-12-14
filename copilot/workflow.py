from typing import TypedDict
from uuid import uuid4
from .diagnosis import investigate
from .store import Conflict, validate_decision

class State(TypedDict, total=False):
    case_id: str
    order_id: str
    report: dict
    decision: dict


def build_graph(store, sap, checkpointer):
    from langgraph.graph import StateGraph, START, END
    from langgraph.types import interrupt
    def diagnose(state):
        report = store.save(state['case_id'], investigate(state['order_id'],sap))
        return {'report':report}
    def review(state):
        decision=interrupt({'case_id':state['case_id'],'draft':state['report']['draft'],
                            'evidence':state['report']['evidence']})
        validate_decision(decision)
        return {'decision':decision}
    def commit(state):
        store.decide(state['case_id'],state['decision'])
        return {}
    g=StateGraph(State)
    g.add_node('diagnose',diagnose); g.add_node('review',review); g.add_node('commit',commit)
    g.add_edge(START,'diagnose')
    g.add_conditional_edges('diagnose',lambda s:'review' if s['report']['draft'] else END,{'review':'review',END:END})
    g.add_edge('review','commit'); g.add_edge('commit',END)
    return g.compile(checkpointer=checkpointer)

class Copilot:
    def __init__(self,store,graph): self.store,self.graph=store,graph
    @staticmethod
    def config(case_id): return {'configurable':{'thread_id':case_id}}
    def start(self,order_id):
        case_id=str(uuid4())
        with self.store.serialize(case_id):
            self.graph.invoke({'case_id':case_id,'order_id':order_id},self.config(case_id))
            return self.store.get(case_id)
    def review(self,case_id,decision):
        from langgraph.types import Command
        validate_decision(decision)
        with self.store.serialize(case_id):
            current=self.store.get(case_id)
            if current['decision'] is not None:
                if current['decision']!=decision: raise Conflict('Decision is immutable')
                return current
            if current['report']['draft'] is None: raise Conflict('No actionable draft')
            config=self.config(case_id)
            state=self.graph.get_state(config)
            # Recover a committed graph transition interrupted by a process crash.
            if state.values.get('decision') is not None:
                if state.values['decision']!=decision: raise Conflict('Review already recorded')
                self.graph.invoke(None,config)
            else:
                if not any(t.interrupts for t in state.tasks):
                    if state.next: self.graph.invoke(None,config)
                    state=self.graph.get_state(config)
                if not any(t.interrupts for t in state.tasks): raise Conflict('No pending graph approval')
                self.graph.invoke(Command(resume=decision),config)
            return self.store.get(case_id)
