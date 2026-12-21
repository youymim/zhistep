"""Advisory dispute handling. No database writes, model calls, or score promotion."""
from copy import deepcopy
from contracts import messages, validate, require
import json

def clean_input(snapshot):
    # Pass a server-side frozen snapshot only. Do not copy chats, objections or later solutions.
    return {k: deepcopy(snapshot[k]) for k in ('sources','item','answer')}

def blind_messages(snapshot):
    return messages('grade',clean_input(snapshot))

def check(action,data,value):
    return validate(action,data,json.dumps(value,ensure_ascii=False))

def review_input(snapshot, blind_grade):
    d=clean_input(snapshot)
    for label,value in [('prior_grade',snapshot['prior_grade']),('blind_grade',blind_grade)]:
        grade=check('grade',clean_input(snapshot),value)
        require('verdict' in grade, 'blocked grade must remain pending')
        d[label]=grade
    d['objection']=snapshot['objection']
    return d

def route(snapshot,blind_grade,review):
    """Return only a proposed workflow. Inputs must belong to one immutable attempt."""
    d=review_input(snapshot,blind_grade)
    advice=check('review',d,review)
    old,new=d['prior_grade'], d['blind_grade']
    def signature(g):
        return (g['verdict'], sorted((r['id'],r['status']) for r in g['checks']))
    decision=advice.get('decision','pending')
    if decision=='void':
        return 'verify_void'
    if (decision!='uphold' or signature(old)!=signature(new)
        or old['verdict'] in ('unclear','invalid')):
        return 'pending'
    return 'retain_original'
