"""Compare local payment predicates with evidence and directed judicial comparisons."""
from collections import defaultdict
import re

from amounts import MONEY, item_amount, yuan
from ingest import normalized

# Keep financial units explicit. A short 万/亿 form is accepted in prose only.
TOKEN = re.compile(MONEY.pattern + r"|(?<![\d.])\d+(?:\.\d+)?[万亿](?!元|分之|人|件|股|吨)")
STATE = re.compile(
    r"(?P<open>尚未(?:实际)?支?付|未(?:曾|能|予|实际)?支?付|未清偿|没有支付|尚欠|仍欠|欠付|拖欠|欠款|未结清|未偿还|未还款?)"
    r"|(?P<due>判令.{0,16}?支付|判付|应(?:当|予)?支?付|需支付|须支付|应偿还|应给付|剩余货款)"
    r"|(?P<paid>已(?:经)?(?:实际|累计)?支?付|已给付|已偿还|已结清|实付|实际支付|累计支付|仅支付|实际付款|已转账|已转款|已还款?)")
LABEL={'paid':'已付','open':'未付','due':'应付','uncertain':'付款未获证明'}
UNCERTAIN=re.compile("未获证明|证据不足|未能证明|未予认定|无法证明|不能认定|不能证明|未能认定|不足以证明")
DELIM=re.compile("[,。;!?、]")
UP=r"上调|调高|提高|上升|增加|增多|调增|上涨|升|增"
DOWN=r"下调|调低|降低|下降|减少|调减|减低|下跌|降|减"
MOVE=re.compile(r"^[,;]?(?:二审|再审|后|现|被|又|则|已|最终|变更后|改判后|认定|依法|进一步|调整后|的金额)*"
                rf"(?:(?P<up>{UP})|(?P<down>{DOWN})|(?P<neutral>调整|变更|改判|改|变|更正|纠正|→|->))"
                r"(?:至|到|为|成)?(?:人民币)?$")
STAGE=re.compile(r"(?:一审|原审|二审|再审)")
SHORT=re.compile(
    r'(?P<subject>已付|实付|已支付|实际支付|判付|应付|尚欠|未付|欠款|付款认定)'
    r'(?:金额|数额|款项|款|货款|额)?(?:较一审|比一审|较原审|比原审|有所|被)?'
    r'(?P<verb>增加|减少|上调|下调|调增|调减|提高|降低|增至|降至|上升|下降)')
def value(m):
    raw=m.group()
    return yuan(raw+'元' if raw[-1] in '万亿' else raw)

def parts(text):
    s=normalized(text)
    vals=list(TOKEN.finditer(s))
    for j,m in enumerate(vals):
        left=vals[j-1].end() if j else 0
        right=vals[j+1].start() if j+1<len(vals) else len(s)
        lead=DELIM.split(s[left:m.start()])[-1]
        tail=DELIM.split(s[m.end():right])[0]
        yield value(m), lead, tail

def state(lead,tail,kind=None):
    if UNCERTAIN.search(lead+tail):
        return 'uncertain'
    found=list(STATE.finditer(lead))
    post=STATE.match(re.sub(r"^(?:货款|款项|价款|本金|款|均|仍|已被判令){0,2}",'',tail))
    if post and not found:
        return post.lastgroup
    if found:
        return found[-1].lastgroup
    if kind=='判项' and re.search("支付|给付|赔偿|偿还|返还",lead):
        return 'due'
    if kind=='事实' and re.search(r"支付|转款|转账|还款|汇款",lead):
        return 'paid'
    return None

def evidence(i):
    info=defaultdict(set)
    for n,p,s in parts(i['quote']):
        v=state(p,s,i['kind'])
        if v:
            info[n].add(v)
    return info

def verify_state(label,text,refs,items):
    pool=defaultdict(set)
    for k in refs:
        for n,states in evidence(items[k]).items():
            pool[n].update(states)
    mentions=list(parts(text))
    if not mentions and len(refs)==1 and len(pool)==1 and re.fullmatch(
            r"(?:已付|已支付|实付|应付|未付|未支付|尚未支付|尚欠|未清偿)[。!]?",normalized(text)):
        mentions=[(next(iter(pool)),normalized(text),'')]
    for n,p,s in mentions:
        desc=state(p,s)
        if not desc or desc=='uncertain' or not pool[n]:
            continue
        allowed=pool[n]
        if desc in allowed:
            continue
        if desc=='due' and 'open' in allowed:
            continue
        detail='、'.join(LABEL[t] for t in sorted(allowed))
        raise ValueError(f'{label} 付款状态不符，{n:,f}元引文为{detail}，摘要写作{LABEL[desc]}。请核对 {"、".join(refs)}')

def transitions(text):
    s=normalized(text)
    tokens=list(TOKEN.finditer(s))
    for j,(a,b) in enumerate(zip(tokens,tokens[1:])):
        start=tokens[j-1].end() if j else 0
        prev=DELIM.split(s[start:a.start()])[-1]
        gap=s[a.end():b.start()]
        if len(gap)>48:
            continue
        move=MOVE.fullmatch(gap)
        if move:
            sign=1 if move['up'] else -1 if move['down'] else 0
            yield value(a),value(b),sign,prev
        elif gap in ('至','到','为') and prev.endswith(('由','从')):
            yield value(a),value(b),0,prev
        else:
            first,second=STAGE.findall(prev),STAGE.findall(gap)
            if not first or not second or first[-1]==second[-1] or re.search('[。;!?]',gap):
                continue
            k1,k2=state(prev,''),state(gap,'')
            if k1 and k2 and k1!=k2:
                continue
            if first[-1] in ('原审','一审') and second[-1] in ('二审','再审'):
                yield value(a),value(b),0,prev
            elif first[-1] in ('二审','再审') and second[-1] in ('一审','原审'):
                yield value(b),value(a),0,gap

def endpoints(i):
    if i.get("money"):
        return {item_amount(i)}
    # Do not guess which sum is being compared in a multi-amount passage.
    nums={n for n,_,_ in parts(i['quote'])}
    return nums if len(nums)==1 else set()

def verify_changes(label,text,refs,items,pairs):
    def expected_for(lead):
        directions=set()
        category=state(lead,'')
        if category is None and re.search('付款认定|付款金额|认定的付款',lead):
            category='paid'
        for p in pairs:
            x,y=p['a'],p['b']
            if x not in refs or y not in refs or p['axis'] not in ('同案','审级转述'):
                continue
            left,right=items[x],items[y]
            if left['kind']!=right['kind'] or left['key']!=right['key']:
                continue
            if p['result'] not in {'变更','撤销','维持','纠正说理','一致','补充'}:
                continue
            old,new=endpoints(left),endpoints(right)
            if not old or not new:
                continue
            lo,hi=next(iter(old)),next(iter(new))
            meanings=evidence(left)[lo] | evidence(right)[hi]
            if category and meanings and category not in meanings and not (category=='due' and 'open' in meanings):
                continue
            directions.add((lo,hi))
        return directions
    for a,b,sign,lead in transitions(text):
        if sign and (b-a)*sign<=0:
            raise ValueError(f'{label} 金额变化方向与增减用语相反，请核对 {a:,f}元至{b:,f}元')
        directions=expected_for(lead)
        if directions and (a,b) not in directions:
            expected='、'.join(f'{x:,f}元至{y:,f}元' for x,y in sorted(directions))
            raise ValueError(f'{label} 金额变化方向或端点与前后审不符，应核对 {expected}')
        if (a,b) in directions and (b,a) in directions and a!=b:
            raise ValueError(f'{label} 变化方向存在相反的可选口径，请拆分实付与判付并分别引用原文')
    # Short qualitative statements can be checked if the cited comparison is unambiguous.
    for clause in DELIM.split(normalized(text)):
        if re.search(r"未能|不能|不代表|不意味|不等于|并非|假设|如果|是否|可能|待核|主张|请求",clause):
            continue
        for match in SHORT.finditer(clause):
            directions=expected_for(match['subject'])
            if len(directions)!=1:
                continue
            a,b=next(iter(directions))
            sign=1 if re.match(UP,match['verb']) else -1
            if sign*(b-a)<=0:
                raise ValueError(f'{label} 金额变化方向与“{match[0]}”不符，前项{a:,f}元，后项{b:,f}元')

def validate_prose(r,z):
    items=r['items']
    for k,i in items.items():
        verify_state(k,i['value'],[k],items)
        verify_changes(k,i['value'],[k],items,[])
    for n,s in enumerate(r['summary'],1):
        label=f'摘要第{n}条'
        verify_changes(label,s['text'],s['refs'],items,z['comparisons'])
        verify_state(label,s['text'],s['refs'],items)
    for p in z['comparisons']:
        if p['b']:
            refs=[p['a'],p['b']]
            verify_changes('对照 '+'、'.join(refs),p['why'],refs,items,[p])
