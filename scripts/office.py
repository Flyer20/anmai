"""Word and Excel report export."""
import zipfile
from datetime import date
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

DOCS=['01-关联裁判综合分析.docx','06-待核与补件清单.docx']
BOOKS=['02-审级差异.xlsx','03-跨案核对.xlsx','05-原文索引.xlsx']

def word(folder,b,r,z):
    I=r['items']
    def marks(keys):
        return '、'.join(dict.fromkeys(I[k]["at"] for k in keys if k))
    for index,name in enumerate(DOCS):
        doc=Document()
        sec=doc.sections[0]
        sec.page_width,sec.page_height=Inches(8.5), Inches(11)
        sec.top_margin=sec.bottom_margin=sec.left_margin=sec.right_margin=Inches(1)
        for style,size in [('Normal',12),('Title',18),('Heading 1',15)]:
            st=doc.styles[style]
            st.font.name='Times New Roman'
            st.font.size=Pt(size)
            st.font.bold=style!='Normal'
            st.font.color.rgb=RGBColor(0,0,0)
            font=st.element.get_or_add_rPr().rFonts
            for t in list(font.attrib):
                if 'theme' in t.lower(): del font.attrib[t]
            font.set(qn('w:eastAsia'),'宋体' if style=='Normal' else '黑体')
            for edge in st.element.xpath('./w:pPr/w:pBdr/w:bottom'):
                edge.set(qn('w:val'),'nil')
            fmt=st.paragraph_format
            fmt.space_before=Pt(9 if style=='Heading 1' else 0)
            fmt.space_after=Pt(6)
            fmt.line_spacing=1.1
        p=sec.footer.paragraphs[0]
        p.alignment=1
        field=OxmlElement("w:fldSimple")
        field.set(qn("w:instr"),"PAGE")
        p._p.append(field)
        def line(s,label=''):
            p=doc.add_paragraph()
            if label:p.add_run(label+'　').bold=True
            p.add_run(s)
            p.paragraph_format.keep_together=len(s)<340
        def heading(s):
            doc.add_heading(s,1)
        doc.add_heading('待核事项与补充材料' if index else '关联裁判综合分析',0)
        line(r['title'].replace('｜','，')+'。本次核读'+str(len(r['docs']))+'份文书，按程序关系分为'+str(len(set(d['case'] for d in r['docs'].values())))+'组。')
        if not index:
            heading('主要结论')
            for s in r['summary']:
                line(s['text']+'（'+marks(s['refs'])+'）')
            if not r['summary']: line('未归纳独立结论，请查阅逐项对照。')
            heading('裁判文书')
            for k,v in r['docs'].items():
                line(v['number']+'，'+v['stage']+'，'+(v['date'] or '日期待核')+'。',k)
            same=[p for p in z['comparisons'] if p['axis']!='跨案']
            if same:
                heading('审级变化与请求处理')
                for p in same:
                    x,y=p['a'],p['b']
                    if p['result'] in ('明确回应','合并回应','一致') and len(same)>5:continue
                    label=I[x]['key']+'（'+p['result']+'）'
                    line(I[x]['value'].rstrip('。')+'。'+(I[y]['value'].rstrip('。')+'。' if y else '')+p['why'].rstrip('。')+'。（'+marks([x,y]+p.get('via',[]))+'）',label)
            conflicts=[p for p in z['comparisons'] if p['result']=='冲突线索']
            if conflicts or r['external']:
                heading('跨案核对')
                for p in conflicts:
                    a,c=p['a'],p['b']
                    line(f"{I[a]['key']}，{I[a]['value']}，对照项为{I[c]['value']}。{p['why']}。（{marks([a,c])}）")
                for e in r['external']:line(e['why']+'（'+e['at']+'）',e['number'])
        else:
            heading('核读范围')
            for k,n,m,a,c in z['coverage_rows']:
                line(f"{r['docs'][k]['stage']}，核读 {n}/{m} 段，请求及理由 {a} 项，判项及费用 {c} 项。",k)
            heading('优先核对的材料')
            for j,s in enumerate(z['pending'],1):
                line(s,str(j)+'.')
            if not z['pending']:line("未另列补件事项。")
            if z['fact_candidates']:
                heading('尚未逐对核对的事项')
                for a,c,why in z['fact_candidates']:
                    line(f"{I[a]['key']}与{I[c]['key']}，{why}。（{marks([a,c])}）")
        if z['impact']:
            heading('变更后的核查顺序')
            for s in z['impact']:
                dest=z["owner"][s['path'][-1]]
                line(dest+'，'+s['timing']+'。'+'。'.join(s['basis'])+'。核对后案是否另有独立依据。（'+marks(s['path']+s['change'])+'）',s['priority'])
        line('段号对应原文索引。冲突和影响路径仅供复核，裁判效力与后续处理仍需结合完整材料判断。')
        doc.save(folder/name)

def workbooks(b,r,z):
    I=r['items']
    U={v['id']:v for d in b['documents'] for v in d['units']}
    def ref(k):
        return I[k]['at']+' '+I[k]['value'] if k else '未定位'
    def tab(name,title,fields,widths,rows):
        return dict(name=name,title=title,fields=fields.split(),widths=widths,rows=rows)
    out=[]
    for j,label in enumerate(['审级对照','跨案核对']):
        rows=[p for p in z['comparisons'] if (p['axis']=='跨案')==bool(j)]
        tabs=[tab(label,('同案裁判变化与回应','跨案事项逐项核对')[j],'事项 范围 前项及段号 对照项及段号 判断 依据及限制',
          [26,14,36,36,16,49],[[I[p['a']]['key'],p['axis'],ref(p['a']),ref(p['b']) if p['b'] else p['doc_b']+' 未定位',p['result'],p['why']+' '+' '.join(I[v]['at'] for v in p.get('via',[]))] for p in rows])]
        cash=[p for p in rows if p.get("compare_money")]
        if cash:
            tabs.append(tab("金额变化","同口径人民币金额对照","项目 前项段号 对照段号 前项（元） 后项（元） 后减前（元）",
              [29,16,16,21,21,22],[[I[p["a"]]['key'],I[p['a']]['at'],I[p['b']]['at'],float(p['left_yuan']),float(p['right_yuan']),None] for p in cash]))
        if j:
            tabs.append(tab('影响路径','变更事项的直接及间接采用','核查次序 变化出处 采用顺序 时间关系 核验内容',[19,23,36,27,56],[
                [s['priority'],'、'.join(I[k]['at'] for k in s['change']),' 至 '.join(I[k]['at'] for k in s['path']),s['timing'],'。'.join(s['basis'])] for s in z['impact']]))
            tabs.append(tab('缺件与候选','未完成的外案与候选核对','来源 待核对象 提示',[28,36,66],
                [[e['at'],e['number'],e['why']] for e in r['external']]+[[ref(a),ref(c),why] for a,c,why in z['fact_candidates']]))
        out.append(dict(file=BOOKS[j],tabs=tabs))
    out.append(dict(file=BOOKS[2],tabs=[
        tab('摘录索引','引文与裁判认定主体','编号 段号 位置 类别 归属 摘要 引文',[18,14,13,14,26,41,68],
            [[k,v["at"],U[v['at']]['place']+(' OCR' if U[v['at']]['ocr'] else ''),v["kind"],v["role"]+' '+v["speaker"],v["value"],v["quote"]] for k,v in I.items()]),
        tab('文书目录','文书编号与原始文件','编号 文件 案号 法院 程序 裁判日期 状态',[15,36,32,29,16,18,26],
            [[d['id'],d['name'],m['number'],m['court'],m['stage'],m['date'] or None,m['status']] for d in b['documents'] for m in [r['docs'][d['id']]]])]))
    return out

def excel(folder, books):
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    for book in books:
        workbook = Workbook()
        workbook.remove(workbook.active)
        for spec in book["tabs"]:
            sheet = workbook.create_sheet(spec["name"])
            sheet.sheet_view.showGridLines = False
            sheet.freeze_panes = "C6"
            sheet.column_dimensions["A"].width = 3
            sheet["B2"] = spec["title"]
            sheet["B2"].font = Font(name="Calibri", size=14, bold=True, color="233B50")
            sheet["B3"] = spec["name"]
            sheet.row_dimensions[2].height = 23
            fields = spec["fields"]
            for column, (field, width) in enumerate(zip(fields, spec["widths"]), 2):
                sheet.column_dimensions[get_column_letter(column)].width = width
                header = sheet.cell(5, column, field)
                header.font = Font(bold=True, color="203748")
                header.fill = PatternFill("solid", fgColor="F2F2F2")
                header.alignment = Alignment(horizontal="center")
                sheet.cell(2, column).border = Border(bottom=Side(style="thin", color="9BB8CA"))
            rows = spec["rows"] or [["本批未列此类条目"]]
            for index, row in enumerate(rows, 6):
                for column, value in enumerate(row, 2):
                    cell = sheet.cell(index, column)
                    field = fields[column - 2]
                    if value and field == "裁判日期":
                        cell.value = date.fromisoformat(value)
                        cell.number_format = "yyyy-mm-dd"
                    elif isinstance(value, str):
                        value = ILLEGAL_CHARACTERS_RE.sub(" ", value)
                        if len(value.encode("utf-16-le")) // 2 > 32000:
                            raise ValueError("请拆分过长摘要")
                        cell.value = value
                        cell.data_type = "s"
                    else:
                        cell.value = value
                    cell.font = Font(color="203748")
                    cell.alignment = Alignment(vertical="center", wrap_text=True)
                    if index % 2:
                        cell.fill = PatternFill("solid", fgColor="F2F7FA")
                if spec["name"] == "金额变化" and spec["rows"]:
                    sheet[f"G{index}"] = f"=F{index}-E{index}"
                    for column in "EFG":
                        cell = sheet[f"{column}{index}"]
                        cell.number_format = "#,##0.00;[Red](#,##0.00);0.00"
                        cell.alignment = Alignment(horizontal="right", vertical="center")
        workbook.save(folder / book["file"])


def deliver(folder, b, r, z):
    word(folder, b, r, z)
    excel(folder, workbooks(b, r, z))
    for name in DOCS + BOOKS:
        with zipfile.ZipFile(folder / name) as package:
            if package.testzip():
                raise ValueError("导出文件损坏 " + name)
