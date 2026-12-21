"""Test workflow only. Simulated model mistakes are deliberately included."""
from appeals import blind_messages, review_input, route
from contracts import read, require, validate
from copy import deepcopy
import json

def test_appeals():
    base=read('examples/cpp.review.json')
    original=deepcopy(base)
    def simulate(kind):
        g=deepcopy(base['prior_grade'])
        g['verdict']='partial' if kind=='missing' else kind
        g['checks'][1]['status']={'partial':'contradicted','unclear':'uncertain','correct':'met','missing':'missing'}[kind]
        if kind=='correct':
            g['focus']=''
        if kind=='missing':
            g['checks'][1]['quote']=''
        return g
    cases=read('tests/appeal_cases.json')
    for c in cases:
        d=deepcopy(base)
        d['prior_grade']=simulate(c['old'])
        d['later_teacher_reply']='这是之后的例解'
        blind=json.loads(blind_messages(d)[1]['content'])
        require(set(blind)=={'sources','item','answer'} and blind['answer']==base['answer'],'input leakage')
        new=simulate(c['new'])
        advice={'decision':c['advice'],'source_ids':['C1','C2'],'reason':'模拟复核建议',
                'repair':'' if c['advice']=='uphold' else '需进一步核对'}
        before=deepcopy(d)
        require(route(d,new,advice)==c['expect'],c['name'])
        require(d==before,'snapshot changed')
    require(route(base,base['prior_grade'],{'blocked':'conflict','need':'需原文'})=='pending','block')
    changed=simulate('correct')
    changed['checks'][1]['quote']='cout直接读取tickets然后输出'
    try:
        review_input(base,changed)
    except ValueError as e:
        require('unverified quote' in str(e),'wrong error')
    else:
        raise ValueError('invented quote accepted')
    require(base==original,'original changed')
    print('PASS',len(cases),'dispute routes + blocked review + fabricated quote (simulated inputs)')

if __name__=='__main__':
    test_appeals()
