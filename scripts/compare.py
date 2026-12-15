"""Validate anchored readings and derive review leads without deciding legal effect."""
import re
from collections import defaultdict, deque
from datetime import date
from decimal import Decimal
from ingest import normalized, AMOUNT

KINDS = "事实 陈述 证据 说理 判项 争点 上诉 程序 费用 诉请 理由 法条".split()
RESULTS = "一致 维持 补充 变更 撤销 纠正说理 采信变化 冲突线索 口径不同 待核 陈述差异 明确回应 合并回应 部分回应 未定位回应 未见记载".split()
CHANGES = {"变更","撤销","纠正说理","采信变化"}
STAGES = {"二审","再审","重审","再审审查","后续程序"}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def required(obj, names, where):
    for n in names.split():
        check(isinstance(obj.get(n), str) and obj[n].strip(), f"{where} 缺少 {n}")


def amount(i):
    from amounts import item_amount
    return item_amount(i)


def analyze(bundle, r):
    src = {u["id"]:u for d in bundle["documents"] for u in d["units"]}
    docs, items = r["docs"], r["items"]
    check(set(docs)=={d["id"] for d in bundle["documents"]}, "须逐件登记文书")
    check(items and isinstance(items,dict), "尚未填写裁判摘录")
    check(isinstance(r["pending"],list) and all(isinstance(x,str) for x in r['pending']), "pending 格式错误")
    notes = list(r["pending"])
    def cited(i, obj, expected=None):
        required(obj, "at quote", i)
        at = obj["at"]
        check(at in src and (not expected or at.split('.')[0]==expected), f"{i} 定位错误 {at}")
        q = normalized(obj["quote"])
        check(len(q)>=4 and q in normalized(src[at]["text"]), f"{i} 引文与 {at} 不符或不足4字")
        return at.split('.')[0]
    for d,meta in docs.items():
        required(meta,"case number court stage status", d)
        if meta['date']:
            date.fromisoformat(meta['date'])
        content = normalized("".join(u["text"] for u in src.values() if u["id"].startswith(d+".")))
        if normalized(meta["number"]) not in content or normalized(meta['court']) not in content:
            notes.append(d+" 法院或案号未在正文直接匹配，须核对。")
    owner = {}
    for k,i in items.items():
        check(re.fullmatch("[A-Za-z][a-zA-Z0-9_-]{0,45}",k), "摘录ID无效 "+k)
        required(i,"kind key speaker value role", k)
        check(i["kind"] in KINDS and i["role"] in ("本院","转述","当事人","其他"), "摘录类别或归属错误 "+k)
        owner[k]=cited(k,i)
        if i.get('money'):
            amount(i)
        if i.get('time'):
            date.fromisoformat(i['time'])
    for d in docs:
        check(d in owner.values() or any(d in n for n in notes), d+" 未摘录，请列明缺口")
    def before(a,b):
        x,y=docs[a]['date'],docs[b]['date']
        check(not (x and y and x>y), f"先后顺序异常 {a} → {b}")
    procedural = defaultdict(set)
    for j,e in enumerate(r['relations']):
        required(e,"kind from to why",str(j))
        a,b=e['from'],e['to']
        check(a in docs and b in docs and a!=b and e["kind"] in STAGES|{"关联","引用"}, "文书关系有误")
        cited(e["kind"],e,b)
        if e["kind"] in STAGES:
            check(docs[a]["case"]==docs[b]["case"], "不同案件不能标成前后审")
            before(a,b)
            procedural[a].add(b)
    def reachable(a,b):
        todo,done=[a],set()
        while todo:
            d=todo.pop()
            if d in done:
                continue
            if d==b:
                return True
            done.add(d)
            todo.extend(procedural[d])
        return False
    check(not any(reachable(b,a) for a,targets in list(procedural.items()) for b in targets), "审级关系循环")
    depends=defaultdict(list)
    for e in r['relies']:
        required(e,"base used why","采用")
        x,y=e['base'],e['used']
        a,b=owner[x],owner[y]
        check(a!=b and docs[a]["case"]!=docs[b]["case"], "跨案采用关系需来自两个案件")
        check(all(items[z]['role']=="本院" and items[z]['kind'] in ("事实","证据","判项","说理") for z in [x,y]),"采用须有双方原审法院直接认定")
        cited(x+"→"+y,e,b)
        before(a,b)
        depends[x].append(y)
    derived, seeds=[],[]
    for j,p in enumerate(r['pairs']):
        required(p,"a result why",str(j))
        x,y,res=p["a"],p["b"],p["result"]
        f,g=items[x],items[y] if y else {}
        a,b=owner[x],owner[y] if y else ""
        check(res in RESULTS and x!=y,"对照类别或摘录有误 "+x)
        check(bool(y)==(res not in {"未定位回应","未见记载"}),"请核对空缺项 "+x)
        for v in p.get('via',[]):
            check(v in items,"辅助依据不存在 "+str(v))
        if not y:
            check(p.get('target') in docs, "未定位项需要 target 文书")
            b=p['target']
        same=docs[a]['case']==docs[b]['case']
        axis="文内" if a==b else "同案" if same else "跨案"
        if a==b and (f['role']=="转述" or g.get('role')=="转述"):
            axis="审级转述"
        if res=="冲突线索":
            check(not same and f["role"]==g["role"]=="本院" and f["kind"]==g["kind"]=="事实"
                  and f['key']==g['key'] and p.get('comparable') is True,"冲突线索须为跨案同口径直接事实认定")
        if res in CHANGES:
            check(same and g["role"]=="本院" and f["role"] in {"本院","转述"} and f["key"]==g["key"],"变更需对齐同案事项及归属")
            check((a==b and f["role"]=="转述") or (a!=b and reachable(a,b)), "缺少前后审关系")
            if a!=b and f["role"]=="本院":
                seeds.append((x,y,res))
        delta=""
        if p.get("compare_money"):
            check(y and f["key"]==g["key"] and f["kind"]==g["kind"] and p.get('comparable') is True and
                  all(i.get('money') and i['role']!='当事人' for i in [f,g]), "金额不可直接比较")
            delta=f"{amount(g)-amount(f):+,f} 元"
        derived.append(dict(**p,axis=axis,delta=delta,doc_a=a,doc_b=b))
    impact=[]
    for x,y,res in seeds:
        queue=deque([[x]])
        seen={x}
        while queue:
            path=queue.popleft()
            for u in depends[path[-1]]:
                if u in seen:
                    continue
                seen.add(u)
                chain=path+[u]
                queue.append(chain)
                first,second=docs[owner[y]]['date'],docs[owner[u]]['date']
                timing="日期待核" if not first or not second or first==second else (
                    "后案裁判早于变更" if second<first else "后案裁判晚于变更")
                impact.append(dict(change=[x,y],result=res,path=chain,timing=timing))
    from quality import audit
    return audit(bundle,r,dict(comparisons=derived,impact=impact,pending=notes,owner=owner))
