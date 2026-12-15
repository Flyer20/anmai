"""Command-line entry point. Intermediate and final files stay in a separate folder."""
import argparse
import hashlib
from html import escape
import json
from pathlib import Path
import re
import sys
import tempfile

from ingest import build
from compare import analyze, check
from quality import template,inventory,matches


def dumps(data):
    return json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)


def save(folder,name,s):
    (folder/name).write_text(s,encoding="utf-8",newline="\n")


def unique(pairs):
    out={}
    for k,v in pairs:
        check(k not in out, "JSON 重复字段 "+k)
        out[k]=v
    return out


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)


def digest(bundle):
    return hashlib.sha256(dumps(bundle).encode()).hexdigest()


def prepare(args):
    out=args.out.resolve()
    check(not out.exists(),"请指定不存在的新工作目录")
    if args.ocr_libs:
        sys.path.insert(0,str(args.ocr_libs.resolve(strict=True)))
    b=build(args.inputs,out,args.ocr)
    rec=dict(bundle_hash=digest(b),title="关联裁判核对报告",docs={},items={},relations=[],pairs=[],relies=[],pending=[])
    rec.update(template(b))
    lines=[]
    for d in b["documents"]:
        k=d['id']
        rec["docs"][k]=dict(case="",number=d["number"] or "待核",date="",court="",stage="",status="待核")
        lines.extend([f"\n=== {k}  {d['name']}  {d['number']}  日期候选 {d['date_hint']} ===",*d['warnings']])
        for u in d["units"]:
            lines.append(f"[{u['id']} {u['place']}{' OCR' if u['ocr'] else ''}] {u['text']}")
    out.mkdir(parents=True)
    save(out,"bundle.json",dumps(b))
    save(out,"source.txt","\n".join(lines))
    save(out,"review.json",dumps(rec))
    save(out,"inventory.json",dumps(inventory(b)))
    save(out,"clues.json",dumps({**b,"documents":[{k:v for k,v in d.items() if k!="units"} for d in b["documents"]]}))
    print(out, len(b["documents"]),"份可读",len(b["candidates"]),"组关联候选")
    for d in b['documents']:
        for msg in d["warnings"]:
            print(d["id"],msg)
    for k in ['skipped','errors']:
        for f,msg in b[k]:
            print(f,msg)


STYLE="""
*{box-sizing:border-box}body{margin:auto;max-width:1240px;background:#f3f6f7;color:#172f3b;font:15px/1.7 system-ui,'Microsoft YaHei',sans-serif;padding:3vw}
header{padding:24px 30px;background:#143547;color:white;border-top:5px solid #2ca897}h1{font-size:26px;margin:.4em 0}
h2{font-size:19px;margin:30px 0 10px}aside{display:flex;gap:12px;flex-wrap:wrap;margin:14px 0}
article{background:white;padding:12px 18px;flex:1;min-width:145px;border-left:4px solid #208577}
strong{display:block;font-size:23px}nav a{padding-right:12px}a{color:#056c68}section{overflow:auto}
table{background:white;border-collapse:collapse;width:100%;font-size:14px}
td,th{text-align:left;vertical-align:top;border-bottom:1px solid #dfe7e9;padding:10px;min-width:5em;overflow-wrap:anywhere}
th{background:#dae6eb;white-space:nowrap}tr:target, tr:hover{background:#fff3d6}
figure{margin:5px 0;display:flex;align-items:center;gap:10px;flex-wrap:wrap;background:white;padding:12px}
b{background:#deefea;padding:5px 10px;border-radius:4px}small{color:#496576}summary{cursor:pointer}
@media print{body{padding:0;font-size:11px;background:white}th,td{font-size:10px;min-width:0;padding:4px}section{overflow:visible}tr{break-inside:avoid}nav{display:none}header{background:none;color:black}}
"""


def render(bundle,r,data):
    docs,items,owner=r["docs"],r["items"],data["owner"]
    units={u['id']:u for d in bundle['documents'] for u in d['units']}
    def loc(o):
        u=units[o["at"]]
        return u['id']+" "+u["place"]+(" OCR" if u['ocr'] else "")
    def cite(o):
        return loc(o)+" · "+o['quote']
    def ref(key):
        return "〔"+key+"〕"
    def item(key):
        i=items[key]
        return ref(key)+owner[key]+" "+i['speaker']+" · "+i["value"]
    def node(k):
        return k+" "+docs[k]['stage']+" "+docs[k]['number']
    def h(s):
        return escape(str(s))
    def linked(s):
        return re.sub(r"〔([A-Za-z][\w-]*)〕",lambda m:f'<a href="#src-{m[1]}">{m[0]}</a>' if m[1] in items else m[0],h(s))
    def md(s):
        return re.sub(r'([\\|`*_\[\]~!])',r'\\\1',h(s).replace("\n"," "))
    title=r["title"]
    comparisons=data['comparisons']
    conflicts=[items[p['a']]['key'] for p in comparisons if p["result"]=="冲突线索"]
    stats=[("文书",len(docs)),("案件分组",len({v["case"] for v in docs.values()})),("对照项",len(comparisons)),
           ("疑似冲突事项",len(set(conflicts))),("冲突对照组",len(conflicts)),("影响路径",len(data["impact"]))]
    disclaimer="仅依据本批材料。冲突与影响均为复核线索，不能据此判断裁判错误、失效或救济结果。"
    html=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
          '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
          f'<title>{h(title)}</title><style>{STYLE}</style><body><header>案脉　 /　裁判核对<h1>{h(title)}</h1>{disclaimer}点击摘录编号可查原文。</header><aside>',
          *(f'<article>{k}<strong>{n}</strong></article>' for k,n in stats),'</aside>']
    nav=len(html)
    html.append("")
    links=[]
    markdown=["# "+md(title),disclaimer+"可在文末原文索引中检索摘录编号。","　".join(f"{k} {n}" for k,n in stats)]
    def table(name,heads,rows,ids=None):
        n=len(links)+1
        links.append(f'<a href="#t{n}">{name}</a>')
        html.append(f'<h2 id="t{n}">{n:02}　{name}</h2>')
        markdown.append("## "+name)
        if not rows:
            msg="本批材料未生成该类条目。"
            html.append("<small>"+msg+"</small>")
            markdown.append(msg)
            return
        headers=heads.split()
        html.append("<section><table><thead><tr>"+"".join("<th>"+v+"</th>" for v in headers)+"</tr></thead><tbody>")
        lines=["| "+" | ".join(headers)+" |","|"+"---|"*len(headers)]
        for j,row in enumerate(rows):
            attr=f' id="src-{ids[j]}"' if ids else ""
            html.append(f"<tr{attr}>"+"".join("<td>"+linked(s)+"</td>" for s in row)+"</tr>")
            lines.append("| "+" | ".join(md(s) for s in row)+" |")
        html.append("</tbody></table></section>")
        markdown.append("\n".join(lines))
    table("核查结论（"+r["scope"]+"）","结论 依据",[(s["text"]," ".join(ref(k) for k in s["refs"])) for s in r["summary"]])
    warnings=[("待核",v) for v in data["pending"]]
    table("声明核读范围","文书 已读段 总段 诉请及理由 判项及费用",data["coverage_rows"])
    table("材料范围与待核事项","来源 说明",warnings)
    table("案件与审级","分组 文书 文件 法院 案号 程序 裁判日期 状态",
          [(m['case'],d['id'],d['name'],m['court'],m['number'],m['stage'],m['date'] or '待核',m['status'])
           for d in bundle['documents'] for m in [docs[d['id']]]])
    edges=[(e['from'],e['kind'],e['to'],e) for e in r['relations']]
    edges+=[(owner[e['base']],"采用 "+ref(e['base'])+" → "+ref(e['used']),owner[e['used']],e) for e in r['relies']]
    if edges:
        html.append("<h2>裁判关系图</h2><small>从前审、来源案指向后审、引用案。关联仅表示对照方向。</small>")
        for a,k,b,e in edges:
            html.append(f"<figure><b>{h(node(a))}</b> ── {linked(k)} → <b>{h(node(b))}</b></figure>")
    table("关系依据","来源 关系 目标 依据 原文",[(a,k,b,e["why"],cite(e)) for a,k,b,e in edges])
    table("原件缺失的外案","案号 类型 说明 引文",[(e['number'],e['kind'],e['why'],cite(e)) for e in r['external']])
    table("变更影响追踪","复核次序 层级 上游变化 待核路径 时间关系",
          [(z["priority"],"直接" if len(z["path"])==2 else "间接",item(z['change'][0])+" → "+item(z['change'][1]),
            " → ".join(item(k) for k in z['path']),z["timing"]) for z in data["impact"]])
    for label,axes in [("同案变化与回应",{"同案","文内","审级转述"}),("跨案核对",{"跨案"})]:
        table(label,"范围 事项 前项 对照项 结论 金额差额（后减前） 理由与依据",
              [(p['axis'],items[p['a']]['kind']+" · "+items[p['a']]['key'],item(p["a"]),
                item(p["b"]) if p['b'] else p['doc_b']+" 未定位",p["result"],p['delta'] or "—",
                p["why"]+" "+" ".join(ref(k) for k in p.get('via',[]))) for p in comparisons if p['axis'] in axes])
    table("尚未逐对核读的候选","事项甲 事项乙 提醒",[(item(a),item(b),msg) for a,b,msg in data["fact_candidates"]])
    table("金额勾稽（元）","算式 计算值 文载值 差额 依据", [(" + ".join(map(ref,v['plus']))+"".join(" − "+ref(k) for k in v.get("minus",[]))+" = "+ref(v["expected"]),v['net'],v['given'],v['gap'],v['why']) for v in data['balances']])
    table("主体与简称","名称 别名 理由 原文",[(e['canonical'],e['alias'],e['why'],cite(e)) for e in r["entities"]])
    events=[(m["date"] or "待核",k,"裁判",node(k)) for k,m in docs.items()]
    events+=[(v["time"],owner[k],v['speaker'],item(k)) for k,v in items.items() if v.get("time")]
    table("事件时间线","日期 文书 来源 事件",sorted(events))
    table("原文索引","编号 定位 类别 归属 事项 摘要 原文",
          [(k,loc(v),v["kind"]+" "+v.get("finding",""),v["role"]+" · "+v["speaker"],v['key'],v['value'],v["quote"]) for k,v in items.items()],list(items))
    html[nav]="<nav>"+"".join(links)+"</nav>"
    return "\n".join(html)+"</body></html>", "\n\n".join(markdown)+"\n"


def report(args):
    b,r=load(args.run/"bundle.json"),load(args.run/"review.json")
    r.pop("version",None)
    check(r["bundle_hash"]==digest(b),"材料校验失败，请重新提取和核读")
    if args.task=="match":
        print(dumps(matches(r)))
        return
    data=analyze(b,r)
    if args.task=="check":
        print(dumps({k:data[k] for k in ("coverage_rows","pending","fact_candidates","balances")}))
        return
    html,md=render(b,r,data)
    version=hashlib.sha256(dumps(r).encode())
    for source in sorted(Path(__file__).parent.glob("*")):
        if source.suffix in {".py",".mjs"}:
            version.update(source.read_bytes())
    target=args.run/(("core-" if args.core else "report-")+version.hexdigest()[:12])
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=args.run) as temp:
            folder=Path(temp)/"result"
            folder.mkdir()
            save(folder,"report.html",html)
            save(folder,"report.md",md)
            save(folder,"analysis.json",dumps({**r,**data}))
            if not args.core:
                from office import deliver
                deliver(folder,b,r,data)
            folder.rename(target)
    else:
        if not args.core:
            from office import DOCS,BOOKS
            check(all((target/n).is_file() for n in DOCS+BOOKS),"既有报告缺文件，请使用新的工作目录")
        check((target/"report.html").read_text(encoding="utf-8")==html and
              (target/"report.md").read_text(encoding="utf-8")==md and
              load(target/"analysis.json")=={**r,**data},"报告目录已存在且内容有变，请另建工作目录")
    print(target.resolve(),len(data["comparisons"]),"项对照",len(data["impact"]),"条影响路径")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="案脉 · 裁判核对")
    cmd=parser.add_subparsers(required=True,dest="task")
    pre=cmd.add_parser("prepare")
    pre.add_argument("inputs",nargs="+",type=Path)
    pre.add_argument("-o","--out",required=True,type=Path)
    pre.add_argument("--ocr",choices=['auto','always','never'],default='auto')
    pre.add_argument("--ocr-libs",type=Path)
    pre.set_defaults(fn=prepare)
    for name in ("report","check","match"):
        post=cmd.add_parser(name)
        post.add_argument("run",type=Path)
        if name=="report":
            post.add_argument("--core",action="store_true")
        post.set_defaults(fn=report)
    args=parser.parse_args()
    try:
        args.fn(args)
    except (ValueError,TypeError,KeyError,AttributeError,OSError,ImportError,RuntimeError) as exc:
        parser.exit(2, f"未完成，请核对输入和字段 {exc}\n")
