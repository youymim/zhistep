"""Offline smoke tests and optional evaluation of saved responses."""
from contracts import ACTIONS, read, messages, validate, schema, require
from jsonschema import Draft202012Validator, ValidationError
import json
import sys
from pathlib import Path

def pack(x):
    return json.dumps(x,ensure_ascii=False)

def example(a,kind):
    return read(f'examples/{a}.{kind}.json')

def test():
    from check_appeals import test_appeals
    test_appeals()
    for action in (*ACTIONS,'blocked'):
        Draft202012Validator.check_schema(schema(action))
    for a in ACTIONS:
        inp,out=example(a,'input'),example(a,'output')
        require(validate(a,inp,pack(out))==out,'roundtrip error')
        require(json.loads(messages(a,inp)[1]['content'])==inp, 'serialization error')
        Draft202012Validator(schema(a)).validate(read(f'prompts/{a}.shape.json'))
        validate(a,inp,pack({'blocked':'conflict','need':'材料有冲突，请补充原文。'}))
    print(f'PASS {len(ACTIONS)} action examples + {len(ACTIONS)} blocked responses, {len(ACTIONS)+1} schemas')
    g=example('grade','output')
    bad=[]
    def add(a,path,value):
        obj=example(a,'output')
        target=obj
        for key in path[:-1]:
            target=target[key]
        target[path[-1]]=value
        bad.append((a,pack(obj),'stop'))
    add('grade',['checks',0,'quote'],'这句话并不存在')
    add('grade',['checks',1,'id'],'R1')
    add('grade',['verdict'],'correct')
    add('grade',['progress'],100)
    add('lesson',['public','source_ids'],['P999'])
    add('lesson',['public','solution'],'泄露')
    add('lesson',['public','exercise'],example('lesson','output')['private']['solution'])
    add('plan',['units'],[])
    add('analyze',['parts',1,'id'],'p1')
    add('analyze',['parts',1,'evidence'],example('analyze','output')['parts'][0]['evidence'])
    add('analyze',['parts',0,'priority'],'S')
    add('roadmap',['chapters',0,'requires'],['A1'])
    add('roadmap',['chapters',1,'requires'],['unknown'])
    add('review',['decision'],'void')
    add('clarify',['reply'],' ')
    bad.extend([('grade','  ','stop'),('grade','{','stop'),('grade',pack(g),'length'),
                ('grade','{"blocked":"conflict","blocked":"conflict","need":"x"}','stop')])
    for a,text,finish in bad:
        try:
            validate(a,example(a,'input'),text,finish)
        except (ValueError,ValidationError):
            continue
        raise RuntimeError('accepted invalid response '+a)
    print('PASS',len(bad),'negative checks')
    # Validate the labeled expectations without pretending a model answered.
    cases=read('tests/cases.json')
    for c in cases:
        d=example('grade','input')
        d['answer']=c['answer']
        synthetic={'verdict':c['verdict'],'feedback':'结构测试','focus':'' if c['verdict']=='correct' else '结构测试',
                   'checks':[{'id':k,'status':v,'quote':'' if v=='missing' else d['answer']} for k,v in c['status'].items()]}
        validate('grade',d,pack(synthetic))
        require(c['answer'] not in messages('grade',d)[0]['content'],'case in system message')
    print('PASS',len(cases),'label consistency checks (no model call)')
    a=[1]
    b=a
    b.append(2)
    require(a==[1,2],'Python example')
    b=[2]
    require(a==[1,2],'rebinding')
    x=[[1]]
    y=x.copy()
    y[0].append(2)
    require(x==[[1,2]] and x is not y,'shallow copy')
    print('PASS Python list examples')

def evaluate(path):
    cases=read('tests/cases.json')
    results=json.loads(Path(path).read_text(encoding='utf-8'))
    require(isinstance(results,list) and len(results)==len(cases),'expected one response per case in order')
    passed=0
    for case,res in zip(cases,results):
        d=example('grade','input')
        d['answer']=case['answer']
        try:
            v=validate('grade',d,res['content'],res['finish_reason'])
            ok=(v.get('verdict')==case['verdict'] and {c['id']:c['status'] for c in v['checks']}==case['status'])
        except (ValueError,ValidationError,TypeError,KeyError):
            ok=False
        print('PASS' if ok else 'FAIL',case['name'])
        passed+=int(ok)
    print(f'Agreement {passed}/{len(cases)}. Review feedback manually.')
    return passed==len(cases)

if __name__=='__main__':
    test()
    if len(sys.argv)>1 and not evaluate(sys.argv[1]):
        sys.exit(1)
