"""Local prompt builder and output checks. Does not perform network requests."""
import json
import re
import unicodedata
from pathlib import Path
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent
ACTIONS = ('plan','lesson','grade','clarify','review','analyze','roadmap','turn')


class OutputIssue(ValueError):
    """Never attach the response, a quote or an untrusted property name to an error."""
    def __init__(self, reason, path=""):
        super().__init__(reason)
        self.reason = reason
        self.path = path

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

def example_shape(action, data, spec):
    """Only program-issued references may cross into the system message."""
    shape = read(f'prompts/{action}.shape.json')
    if action in ('plan', 'lesson', 'clarify', 'review', 'turn'):
        ids = [s['id'] for s in data['sources']]
        require(ids and all(re.fullmatch(r'[A-Za-z0-9_-]{1,64}', i) for i in ids), 'bad input ids')
        obj, fields = shape, spec['properties']
        if action == 'lesson':
            obj, fields = shape['public'], fields['public']['properties']
            if data.get('unit', {}).get('priority') == 'B':
                spec['properties']['private']['properties']['criteria']['maxItems'] = 1
        elif action == 'plan':
            obj, fields = shape['units'][0], fields['units']['items']['properties']
            if data.get('allow_explanation') is not True:
                fields.pop('explanation', None)
                obj.pop('explanation', None)
            if data.get('route', {}).get('priority') == 'B':
                obj['priority'] = 'B'
        obj['source_ids'] = ids[:1]
        fields['source_ids'].update(uniqueItems=True, maxItems=min(6, len(ids)))
        fields['source_ids']['items'] = {'enum': ids}
    elif action == 'grade':
        # Old free-form criterion names stay entirely in the user role.
        rows = data['item']['private']['criteria']
        shape['checks'] = [dict(id=row['id'] if re.fullmatch(r'R[0-9]{1,3}', row['id'])
                                else f'<判据 {n} 的原 id>', status='missing', quote='')
                           for n, row in enumerate(rows, 1)]
        shape['verdict'] = 'incorrect'
    return shape


def messages(action, data):
    require(action in ACTIONS, 'unknown action')
    if action=='analyze':
        analysis_scope(data)
    elif action=='roadmap':
        roadmap_input(data)
    parts = [(ROOT / f'prompts/{p}.txt').read_text(encoding='utf-8') for p in ('base', action)]
    dump = lambda x: json.dumps(x, ensure_ascii=False, separators=(',',':'))
    spec = schema(action)
    shape = example_shape(action, data, spec)
    if 'sources' in data and action != 'grade':
        parts.append('本轮可引用的来源标识为 ' + dump([s['id'] for s in data['sources']]) +
                     '。每项只引用用到的来源，不得重复。一个来源就只填一次，不要补齐数组。')
    blocked = schema('blocked')
    if action == 'lesson':
        blocked['properties']['need']['maxLength'] = 300
    parts += ['成功结构 JSON Schema',dump(spec),'阻塞结构 JSON Schema',dump(blocked),
              '以下只展示 JSON 形状。所有占位文本都应替换，枚举值按当前内容选择。',dump(shape)]
    return [dict(role='system',content='\n'.join(parts)), dict(role='user',content=dump(data))]

def unique(entries):
    d = dict(entries)
    if len(entries) != len(d):
        raise OutputIssue('duplicate_key')
    return d


def decode(content, finish_reason):
    if finish_reason != 'stop':
        raise OutputIssue('truncated' if finish_reason == 'length' else 'unfinished', 'finish_reason')
    if not isinstance(content, str):
        raise OutputIssue('format', 'content')
    text = content.strip().removeprefix('\ufeff').strip()
    if not text:
        raise OutputIssue('empty', 'content')
    # Only remove an exact enclosing JSON fence. Never guess a missing bracket,
    # drop trailing text, repair identifiers or discard additional objects.
    fence = re.fullmatch(r'```(?:json)?[ \t]*\r?\n(.+?)\r?\n```', text, re.S | re.I)
    if fence:
        text = fence.group(1)
    try:
        out = json.loads(text, object_pairs_hook=unique)
    except json.JSONDecodeError:
        raise OutputIssue('invalid_json', 'content') from None
    if not isinstance(out, dict):
        raise OutputIssue('format', 'content')
    return out


def discloses(text, solution):
    """A short answer can occur in given conditions or examples without being asserted."""
    def compact(value):
        return ''.join(unicodedata.normalize('NFKC', value).casefold().split())
    answer = compact(solution).rstrip("。.")
    body = compact(text)
    if not answer:
        return False
    if answer == body.rstrip("。."):
        return True
    # A marked answer is a leak even if the solution includes a longer explanation.
    if re.search(r'(?:正确答案|参考答案|本题答案|答案|正解)(?:就是|是|为|等于|:|=)(?!什么|多少|哪|否|[?？])', body):
        return True
    if len(answer) >= 8 and not answer.isnumeric():
        return answer in body
    if answer not in body:
        return False
    token = re.escape(answer)
    if answer[-1].isdigit():
        token += r'(?!\d)'
    return bool(re.search(r'(?:结果|结论|输出|打印|最终|所以|因此|需要|应当|应选|选择|一共|共计|保留|占用)'
                          r'(?:就是|是|为|等于|:|=|了|要)?[「“\x60]*' + token, body))

def validate(action, data, content, finish_reason='stop'):
    require(action in ACTIONS,'unknown action')
    out = decode(content, finish_reason)
    blocked = 'blocked' in out
    Draft202012Validator(schema('blocked' if blocked else action)).validate(out)
    if blocked:
        require(out['need'].strip(),'empty request')
        return out
    def sources(node, prefix=''):
        ids = node['source_ids']
        if len(ids) != len(set(ids)):
            raise OutputIssue('duplicate_source', prefix + 'source_ids')
        if not set(ids) <= {s['id'] for s in data['sources']}:
            raise OutputIssue('unknown_source', prefix + 'source_ids')
    def filled(*strings):
        require(all(visible(t) for t in strings), 'blank field')
    if action=='lesson':
        public,private=out['public'],out['private']
        sources(public, 'public.')
        filled(public['exercise'],public['explanation'],private['solution'],private['trap'],*private['hints'])
        criteria = private['criteria']
        for field in ('id', 'requirement'):
            values = {''.join(row[field].split()).casefold() for row in criteria}
            if len(values) != len(criteria):
                raise OutputIssue('duplicate_criterion', 'private.criteria.' + field)
        for row in private['criteria']:
            filled(*row.values())
        if private['hints'][0].strip() == private['hints'][1].strip():
            raise OutputIssue('duplicate_hint', 'private.hints')
        for field in ('exercise', 'explanation'):
            if discloses(public[field], private['solution']):
                raise OutputIssue('solution_leak', 'public.' + field)
            if any(s.strip() in public[field] for s in [*private['hints'], private['trap']]):
                raise OutputIssue('hint_leak', 'public.' + field)
    elif action=='turn':
        sources(out)
        kind = out["action"]
        if kind in ("answer", "mixed"):
            require(not data.get("interruption") and data.get("state", "open") in ("open", "feedback"),
                    "not an answer")
        if kind == "mixed":
            question = out["question"]
            text = data.get("student", "")
            filled(question)
            require(question in text and visible(text.replace(question, "", 1).strip(" ，。！？、,.!?")),
                    "unverified mixed question")
        if kind == "preference":
            pref = out["preference"]
            require(pref in data.get("student", "") and re.search("以后|今后|长期|总是|一直|往后", pref),
                    "unverified preference")
        if "review_step" in out:
            step = out["review_step"]
            require(type(step) is int and step in {r["step"] for r in data.get("reviewable", [])},
                    "unknown review step")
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
        for i, node in enumerate(out['units']):
            sources(node, f'units[{i}].')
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
