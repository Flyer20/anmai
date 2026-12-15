"""Source-first coverage, evidence integrity and comparison controls."""
from collections import defaultdict
from datetime import date
from itertools import combinations
import re
from ingest import normalized
from amounts import verify_item, item_amount, reconciliation, amounts, yuan
from payment import validate_prose

RESPONSES=set("明确回应 合并回应 部分回应 未定位回应".split())
NEG=re.compile("不(?:予)?(?:采用|采纳|认可|采信|认定|沿用|援引)|未(?:予)?(?:采用|采信|援引|认可)|拒绝|不以.{0,25}为依据|仅作.{0,6}背景|无关|不足以证明")
POS=re.compile("依据|根据|据此|采信|采用|沿用|援引|予以认可|予以确认|基于|应予认定|据[（(]")
FINDINGS="确认 否定 证据不足 未审查 主张 转述 附条件 部分确认 待核".split()
DIM=["subject","action","object","scope","cutoff"]
def must(ok,msg):
    if not ok:
        raise ValueError(msg)

def inventory(b):
    """Anchors are inspection prompts, not statements of judicial attribution."""
    out={}
    for doc in b['documents']:
        ruling=False
        for u in doc["units"]:
            s=normalized(u["text"])
            if re.search("上诉请求[为:]|上诉请求改|另请求|请求判令|诉讼请求[为:]|请求再审|再审请求|提起上诉,请求",s):
                out[u["id"]]="诉请候选"
            if re.search("(判决|裁定)如下[:：]?",s):
                ruling=True
                s=re.split("(?:判决|裁定)如下[:：]?",s)[-1]
            if ruling:
                if re.search("^(本判决|本裁定|如不服|审判长|审判员|书记员|法官助理|附[:：]|二[〇零0])",s):
                    ruling=False
                elif len(s)>3:
                    out[u["id"]]="主文或费用候选"
            if re.search("^(?:驳回上诉|撤销.{0,70}判决|一审案件受理费|二审案件受理费)",s):
                out[u["id"]]="主文或费用候选"
    return out


def template(b):
    return dict(scope="全案",coverage={d["id"]:{"read":[],"requests":[],"orders":[],"limits":""} for d in b["documents"]},
                exceptions={},external=[],balances=[],entities=[],summary=[])
def cut(v):
    t=normalized(v)
    return {date(int(a),int(b),int(c)).isoformat() for a,b,c in re.findall(
        r"截[至止](?:到|于)?((?:19|20)\d\d)[年/-](\d{1,2})[月/-](\d{1,2})日?",t)}
def signature(i):
    return tuple(normalized(str(i.get("context",{}).get(n,''))) for n in DIM)
def validate_context(k,i):
    c=i.get("context",{})
    for field in DIM:
        must(isinstance(c.get(field),str) and c[field].strip() not in ("","待核","未知","不明","?","无"),k+" 缺少可比维度 "+field)
    days=cut(i['quote'])
    if days:
        must(days=={c['cutoff']},k+" 截止日与原文不一致")
    if c['cutoff']!="不适用":
        date.fromisoformat(c['cutoff'])
    if i.get("money"):
        must(c.get("currency")=="CNY",k+" 请核币种")
    return signature(i)
def dates_equal(x,y):
    a,b=cut(x['quote']),cut(y['quote'])
    if a and b and a!=b:
        return False
    if x.get("time") and y.get("time") and x["time"]!=y["time"]:
        return False
    return True

def block_coverage(b,r,z,units):
    notes=z["pending"]
    items=r["items"]
    actual=inventory(b)
    managed=set()
    reqs=set()
    orders=set()
    totals=[]
    covered=set()
    for d in b["documents"]:
        k=d["id"]
        cv=r["coverage"][k]
        n=len(d["units"])
        checked=set()
        for a,c in cv["read"]:
            must(1<=a<=c<=n,k+" 核读范围有误")
            checked.update(range(a,c+1))
        if len(checked)<n:
            must(cv.get("limits","").strip(),k+" 存在未核读段落")
            notes.append(f"{k} 仅声明核读 {len(checked)}/{n} 段。"+cv["limits"])
        elif cv.get("limits"):
            notes.append(k+" "+cv["limits"])
        covered.update(k+'.'+str(j) for j in checked)
        for key in ["requests","orders"]:
            v=cv[key]
            must(isinstance(v,list) and len(set(v))==len(v),k+" 清单有重复")
            for x in v:
                i=items[x]
                must(z['owner'][x]==k,k+" 清单跨文书 "+x)
                must(i["kind"] in (("诉请","上诉","理由") if key=="requests" else ("判项","费用")),x+" 清单分类不合")
                (reqs if key=="requests" else orders).add(x)
                managed.add(i['at'])
        if not cv["orders"]:
            must(cv.get("limits","").strip(),k+" 未列判项，请说明缺件")
        totals.append([k,len(checked),n,len(cv['requests']),len(cv['orders'])])
    for x,i in items.items():
        must(i["at"] in covered,x+" 没有登记该段核读范围")
        if i["kind"] in ("诉请","上诉","理由"):
            must(x in reqs,x+" 未登记诉请")
        if i["kind"] in ("判项","费用"):
            must(x in orders,x+" 未登记判项")
    for at,reason in r.get('exceptions',{}).items():
        must(at in units and isinstance(reason,str) and len(reason.strip())>=5,"例外须说明具体原因 "+at)
        notes.append(at+" "+reason)
    missing=set(actual)-managed-r['exceptions'].keys()
    must(not missing,"以下诉请或主文候选尚未核查 "+str(sorted(missing)))
    for at,kind in actual.items():
        if at in r['exceptions'] or kind!="诉请候选":
            continue
        s=normalized(units[at]["text"])
        s=re.split(r"事实[和与及]理由|理由如下|事实及理由",s)[0]
        no=len(re.findall(r"(?:^|[:;。])(?:\d{1,2}[.、]|[一二三四五六七八九十]+、)",s))
        count=sum(items[k]['at']==at for k in reqs)
        must(count>=max(1+len(re.findall(r"另(?:行)?请求",s)),no),at+" 可能有多项请求没有拆分")
        if re.search("另(?:行)?请求.{0,18}诉讼费",s):
            must(any(items[k]['at']==at and "诉讼费" in items[k]["quote"] for k in reqs),at+" 缺少费用请求")
    for x in sorted(reqs):
        rows=[p for p in r["pairs"] if p["a"]==x and p["result"] in RESPONSES]
        must(rows,x+" 诉请或上诉理由未核对回应")
        for p in rows:
            if p["b"]:
                ans=items[p["b"]]
                must(ans["role"] in ("本院","转述") and ans["kind"] in ("判项","费用","事实","说理","证据","程序"), x+" 回应应引用法院处理")
                must(r['docs'][z['owner'][x]]['case']==r['docs'][z['owner'][p['b']]]['case'],x+" 不能跨案回应")
            else:
                must(r['docs'][z['owner'][x]]['case']==r['docs'][p['target']]['case'],x+" 未定位回应的目标错误")
            if p["result"] in ("部分回应","未定位回应"):
                note=items[x]["at"]+" "+items[x]["key"]+" "+p["result"]+"。"+p["why"]
                if not any(p["why"] in prev for prev in notes):
                    notes.append(note)
    must(r["pairs"] or (r['scope']=="单件摘录" and len(b['documents'])==1 and not reqs and r['pending']),"未进行对照，不能交付")
    connected=set()
    for p in z["comparisons"]:
        connected.update([p["doc_a"],p["doc_b"]])
    for e in r["relies"]:
        connected.update([z['owner'][e[x]] for x in ("base","used")])
    if len(b["documents"])>1:
        for k in r['docs']:
            must(k in connected or r['coverage'][k].get('limits'), k+" 未参与比对，须说明缺口")
    for e in r['relations']:
        if e["kind"] in ("二审","再审","重审","再审审查","后续程序"):
            a,b1=e['from'],e['to']
            number=normalized(r['docs'][a]['number'])
            must(number!="待核" and number in normalized(units[e["at"]]['text']),"程序依据所在段未找到前案号 "+a)
            linked=set()
            for p in z['comparisons']:
                if (p["doc_a"],p["doc_b"])==(a,b1):
                    linked.update((p["a"],p["b"]))
            for x in r['coverage'][a]['orders']:
                if x not in linked:
                    must(items[x]["at"] in r["exceptions"],x+" 原审判项未作审级对照")
    z["coverage_rows"]=totals
    z["audit_candidates"]=actual


def dependency(e,r,z,units):
    at=e["at"]
    doc=z["owner"][e["base"]]
    q=normalized(e["quote"])
    text=normalized(units[at]["text"])
    # Inspect the surrounding sentence so trimming off a negation cannot authorize adoption.
    context=next((s for s in re.split("[。！？；;]",text) if q.rstrip("。；;！？") in s),text)
    must(not NEG.search(context) and not NEG.search(q),at+" 含否定采用或背景表述，不得自动传播")
    must(POS.search(q) and re.search("本院|法院|判决|裁定",q),at+" 缺明确采用措辞")
    number=normalized(r['docs'][doc]['number'])
    if number not in q or number=="待核":
        ref=e.get("source_at","")
        must(number!="待核" and ref in units and ref.split('.')[0]==at.split('.')[0] and number in normalized(units[ref]['text']),at+" 未定位引用案号")
    must(e.get("basis") in ("核心","共同"),at+" 缺少采用范围")
    for key in ("base","used"):
        it=r["items"][e[key]]
        if it["kind"]=="事实":
            must(it.get("finding") in ("确认","否定"),e[key]+" 不能以待核或证据不足建立依赖")
    base=r['items'][e['base']]
    if base.get('money') and amounts(q):
        must(item_amount(base) in [yuan(t) for t in amounts(q)],at+" 引用金额不含来源项，请核对采用范围")

def audit(b,r,z):
    items=r["items"]
    units={v["id"]:v for d in b['documents'] for v in d['units']}
    must({"scope","coverage","exceptions","external","balances","entities","summary"} <= r.keys(),"核读记录缺少必要字段，请对照工作目录的标注模板补全")
    must(r["scope"] in ["全案","定向","单件摘录"],"scope 错误")
    must(r.get("title","").strip(),"缺少标题")
    if r['scope']!="全案":
        must(r['pending'],"定向核查须写明范围和缺口")
    def sourced(e):
        must(e["at"] in units and len(normalized(e["quote"]))>=4 and normalized(e["quote"]) in normalized(units[e["at"]]['text']),"补充引文不符")
    for e in r.get("entities",[]):
        sourced(e)
        must(e['canonical'] and normalized(e['alias']) in normalized(e['quote']) and e['why'],"主体别名缺乏依据")
    for e in r['external']:
        sourced(e)
        must(e["kind"] in ("采用线索","提及","否定","转述") and e["why"] and normalized(e["number"]) in normalized(e["quote"]), "外案案号或出处有误")
        z["pending"].append(e['at']+" 需核对外案原件 "+e['number']+"，"+e["why"])
    must(r.get("summary"),"请提炼至少一条有出处的核查结论或缺口")
    for s in r.get('summary',[]):
        must(s.get("refs") and all(k in items for k in s["refs"]),"摘要缺依据")
        raw={yuan(t) for k in s['refs'] for t in amounts(items[k]['quote'])}
        must(all(yuan(t) in raw for t in amounts(s["text"])),"摘要金额没有直接引文")
    for k,i in items.items():
        verify_item(k,i)
        if i["kind"]=="事实":
            must(i.get("finding") in FINDINGS,k+" 请选择事实认定状态")
            if i["role"]=="本院" and i["finding"] in ("确认","否定"):
                must(not re.search("证据不足|不能认定|未获证明|未予审查|未能证明|无法认定",i["quote"]),k+" 不能将证据不足当作肯定或否定")
        if i.get("context"):
            validate_context(k,i)
    for d in b["documents"]:
        for u in d["units"]:
            for a,c in re.findall(r"(\d[\d,]*(?:\.\d+)?[亿万]?元)[(（,，]*(?:大写[:：]?)?(?:人民币)?([零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+[元圆]整)", normalized(u['text'])):
                if yuan(a)!=yuan(c):
                    z["pending"].append(u['id']+" 相邻大小写数额不同，核对 "+a+" 与 "+c)
    block_coverage(b,r,z,units)
    for p in z["comparisons"]:
        if not p['b']:
            continue
        x,y=items[p['a']],items[p['b']]
        if p.get("compare_money") or p["result"]=="冲突线索":
            must(dates_equal(x,y),"两项时点不同，禁止直接比较")
            must(validate_context(p['a'],x)==validate_context(p['b'],y),"主体、行为、客体、范围或截止日不同")
            must(p['result'] not in ("待核","口径不同","陈述差异"),"未对齐项目不得计算")
            for it in [x,y]:
                if it['kind']=="事实":
                    must(it["finding"] in ("确认","否定"),"事实未明确认定")
            if p['result']=="冲突线索" and x.get('money') and y.get('money'):
                must(item_amount(x)!=item_amount(y) or x['finding']!=y['finding'],"同值不构成金额冲突")
        if p.get("compare_money"):
            p['left_yuan']=str(item_amount(x))
            p['right_yuan']=str(item_amount(y))
    validate_prose(r,z)
    edges={}
    for e in r['relies']:
        dependency(e,r,z,units)
        edge=e["base"],e["used"]
        must(edge not in edges,"请合并重复采用关系")
        edges[edge]=e
    incoming=defaultdict(int)
    followers=defaultdict(list)
    for a,c in edges:
        followers[a].append(c)
        incoming[c]+=1
        incoming[a]+=0
    queue=[k for k,v in incoming.items() if not v]
    while queue:
        for dest in followers[queue.pop()]:
            incoming[dest]-=1
            if not incoming[dest]:
                queue.append(dest)
    must(not any(incoming.values()),"采用关系存在循环")
    for step in z['impact']:
        path=step["path"]
        chain=[edges[a,c] for a,c in zip(path,path[1:])]
        step["priority"]="一般关注" if len(chain)>1 else "重点关注" if chain[0]["basis"]=="共同" else "优先复核"
        if step["timing"]=="日期待核" or any(units[e["at"]]["ocr"] for e in chain):
            step["priority"]="无法判断"
        step["basis"]=[e['why'] for e in chain]
    z["balances"]=reconciliation(items,r.get('balances',[]))
    for v in z["balances"]:
        if float(v['gap']):
            z['pending'].append(v['why']+" 与文载数相差 "+v['gap']+" 元，复核范围或计算。")
    for d in b["documents"]:
        z['pending'].extend(d["id"]+" "+msg for msg in d['warnings'])
    z['pending'].extend("读取失败 "+k+" "+v for k,v in b['errors'])
    z['pending'].extend("未纳入 "+k+" "+v for k,v in b['skipped'])
    z["pending"]=list(dict.fromkeys(z["pending"]))
    z["fact_candidates"]=matches(r)
    if z["fact_candidates"]:
        z["pending"].append("仍有 "+str(len(z["fact_candidates"]))+" 组候选未直接对照，详见候选清单。")
    return z


def matches(r):
    groups=defaultdict(list)
    items=r['items']
    for k,i in items.items():
        if i.get('context') and i["kind"]=="事实" and i['role']=="本院":
            groups[signature(i)[:3]].append(k)
    seen={frozenset([p["a"],p["b"]]) for p in r.get('pairs',[])}
    hits=[]
    for group in groups.values():
        for a,b in combinations(group,2):
            x,y=items[a],items[b]
            if x["at"].split('.')[0]==y["at"].split('.')[0] or frozenset([a,b]) in seen:
                continue
            flag="口径或日期不同"
            if signature(x)==signature(y) and dates_equal(x,y):
                flag="同口径候选"
                if x.get("money") and y.get("money") and item_amount(x)!=item_amount(y):
                    flag="金额不同，核查版本及证据"
            hits.append([a,b,flag])
    return hits
