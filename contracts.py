"""Local prompt builder and output checks. Does not perform network requests."""
import json
from pathlib import Path
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent
ACTIONS = ('plan','lesson','grade','clarify','review','analyze','roadmap')

def read(path):
    return json.loads((ROOT / path).read_text(encoding='utf-8'))

def require(cond, message):
    if not cond:
        raise ValueError(message)

def schema(action):
    require(action in (*ACTIONS,'blocked'), 'unknown action')
    return read(f'schemas/{action}.json')

def visible(value):
    return isinstance(value,str) and any(c.isprintable() and not c.isspace() for c in value)

def analysis_scope(data):
    """Only the current fragments, never a learner's goal or history, can enter this prompt."""
    require(isinstance(data,dict) and set(data)=={'parts'}, 'unexpected analysis input')
    parts = data['parts']
    require(isinstance(parts,list) and 1 <= len(parts) <= 8, 'bad part count')
    texts = {}
    for part in parts:
        require(isinstance(part,dict) and set(part)=={'id','title','text'}, 'bad part fields')
        uid,text = part['id'],part['text']
        require(visible(uid) and uid not in texts, 'bad part id')
        require(isinstance(part['title'],str) and visible(text), 'bad part content')
        texts[uid] = text
    require(sum(map(len,texts.values())) <= 12000, 'analysis batch too long')
    return texts

def roadmap_scope(data):
    """Only chapters in this batch and explicit prior candidates have usable IDs."""
    chapters,context = data.get('chapters'),data.get('context',[])
    require(isinstance(chapters,list) and 1 <= len(chapters) <= 20, 'bad chapter count')
    require(isinstance(context,list), 'bad context')
    def ids(rows):
        result = set()
        for row in rows:
            uid = row.get('id') if isinstance(row,dict) else None
            require(isinstance(uid,str) and uid.strip() and uid not in result, 'bad chapter id')
            result.add(uid)
        return result
    batch,prior = ids(chapters),ids(context)
    require(batch.isdisjoint(prior), 'ambiguous chapter id')
    return batch,prior

def roadmap_input(data):
    roadmap_scope(data)
    # A chapter can combine several batches. Check each summary, without the per-call ID.
    item = Draft202012Validator(schema('analyze')['properties']['parts']['items'])
    for chapter in data['chapters']:
        require(set(chapter)=={'id','course','title','analysis'}, 'bad chapter fields')
        summaries = chapter['analysis']
        require(isinstance(summaries,list) and summaries, 'missing chapter analysis')
        for row in summaries:
            require(isinstance(row,dict) and 'id' not in row and item.is_valid(row | {'id':chapter['id']}),
                    'invalid chapter analysis')

def messages(action, data):
    require(action in ACTIONS, 'unknown action')
    if action=='analyze':
        analysis_scope(data)
    elif action=='roadmap':
        roadmap_input(data)
    parts = [(ROOT / f'prompts/{p}.txt').read_text(encoding='utf-8') for p in ('base', action)]
    dump = lambda x: json.dumps(x, ensure_ascii=False, separators=(',',':'))
    parts += ['成功结构 JSON Schema',dump(schema(action)),'阻塞结构 JSON Schema',dump(schema('blocked')),
              '以下只展示 JSON 形状。所有占位文本都应替换，枚举值按当前内容选择。',dump(read(f'prompts/{action}.shape.json'))]
    return [dict(role='system',content='\n'.join(parts)), dict(role='user',content=dump(data))]

def unique(entries):
    d = dict(entries)
    require(len(entries)==len(d),'duplicate key')
    return d

def validate(action, data, content, finish_reason='stop'):
    require(action in ACTIONS,'unknown action')
    require(finish_reason=='stop' and isinstance(content,str) and content.strip(), 'incomplete response')
    out = json.loads(content, object_pairs_hook=unique)
    require(isinstance(out,dict),'expected object')
    blocked = 'blocked' in out
    Draft202012Validator(schema('blocked' if blocked else action)).validate(out)
    if blocked:
        require(out['need'].strip(),'empty request')
        return out
    def sources(node):
        ids = node['source_ids']
        require(len(ids)==len(set(ids)) and set(ids) <= {s['id'] for s in data['sources']}, 'bad source')
    def filled(*strings):
        require(all(t.strip() for t in strings), 'blank field')
    if action=='lesson':
        public,private=out['public'],out['private']
        sources(public)
        filled(public['exercise'],public['explanation'],private['solution'],private['trap'],*private['hints'])
        ids=[row['id'] for row in private['criteria']]
        require(len(ids)==len(set(ids)),'duplicate criterion')
        for row in private['criteria']:
            filled(*row.values())
        require(private['hints'][0].strip()!=private['hints'][1].strip(),'duplicate hints')
        require(private['solution'].strip() not in public['exercise']+public['explanation'],'solution copied')
    elif action=='analyze':
        texts = analysis_scope(data)
        rows = out['parts']
        require(len(rows)==len(texts) and {row['id'] for row in rows}==set(texts), 'part mismatch')
        for row in rows:
            require(all(visible(row[k]) for k in ('concepts','skills','evidence')), 'empty analysis')
            require(row['evidence'] in texts[row['id']], 'unverified evidence')
    elif action=='roadmap':
        batch,available = roadmap_scope(data)
        rows = out['chapters']
        require(len(rows)==len(batch) and {row['id'] for row in rows}==batch, 'chapter mismatch')
        skipped = {row['id'] for row in rows if row['priority']=='C'}
        for row in rows:
            filled(row['reason'], row['task'])
            # Strictly earlier prerequisites exclude self-references and cycles.
            deps = set(row['requires'])
            require(deps <= available, 'unknown or later prerequisite')
            require(row['priority']=='C' or deps.isdisjoint(skipped), 'skipped prerequisite')
            available.add(row['id'])
    elif action=='plan':
        seen = set()
        for node in out['units']:
            sources(node)
            filled(node['goal'],node['task'],node['reason'],*node['requires'])
            identity = (''.join(node['goal'].split()), frozenset(node['source_ids']))
            require(identity not in seen, 'duplicate learning goal')
            seen.add(identity)
    elif action in ('review','clarify'):
        sources(out)
        if action=='review':
            filled(out['reason'])
            require(bool(out['repair'].strip()) == (out['decision']!='uphold'), 'bad repair')
        else:
            filled(out['reply'])
    elif action=='grade':
        filled(out['feedback'])
        checks=out['checks']
        if out['verdict']=='invalid':
            require(not checks,'invalid question cannot be scored')
            return out
        ids=[row['id'] for row in data['item']['private']['criteria']]
        require(sorted(ids)==sorted(row['id'] for row in checks),'criterion mismatch')
        for row in checks:
            q=row['quote']
            require((q=='' and row['status']=='missing') or (q.strip() and q in data['answer']), 'unverified quote')
        states={row['status'] for row in checks}
        expected=('unclear' if 'uncertain' in states else 'correct' if states=={'met'}
                  else 'partial' if 'met' in states else 'incorrect')
        require(expected==out['verdict'], 'inconsistent verdict')
        require(bool(out['focus'].strip()) == (expected!='correct'), 'bad focus')
    return out
