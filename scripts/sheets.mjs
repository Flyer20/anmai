import fs from 'node:fs/promises';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
const [out,root]=process.argv.slice(2);
const req=createRequire(path.join(root,'package.json'));
let mod;
try { mod=await import(pathToFileURL(req.resolve('@oai/artifact-tool')).href); }
catch { mod=await import('@oai/artifact-tool'); }
const {Workbook,SpreadsheetFile}=mod;
let input='';
process.stdin.setEncoding('utf8');
for await(const buf of process.stdin) input+=buf;
const data=JSON.parse(input);
const col=j=>String.fromCharCode(66+j);
const font={name:'Helvetica Neue',size:10,color:'#203748'};
function clean(v) {
  if(typeof v!=='string') return v;
  const s=v.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g,' ');
  if(s.length>32000)throw new Error("请拆分过长摘要");
  return /^\s*[=+@-]/.test(s)?"'"+s:s;
}
for(const book of data){
  const wb=Workbook.create();
  for(const t of book.tabs){
    const sh=wb.worksheets.add(t.name);
    const rows=t.rows.length?t.rows:[['本批未列此类条目',...t.fields.slice(1).map(()=>null)]];
    const n=rows.length, end=col(t.fields.length-1);
    const get=s=>sh.getRange(s);
    sh.showGridLines=false;
    const area=get('B2:'+end+(5+n));
    area.format.font=font;
    area.format.verticalAlignment='center';
    get('A1:A'+(n+5)).format.columnWidth=2.83203125;
    get('B2:B3').values=[[t.title],[t.name]];
    get('B2').format.font={...font,size:14,bold:true,color:'#233B50'};
    get('B2:'+end+'2').format.borders={bottom:{style:'thin',color:'#9BB8CA'}};
    get('B2').format.rowHeight=23;
    const header=get('B5:'+end+'5');
    header.values=[t.fields];
    header.format.fill='#F2F2F2';
    header.format.font={...font,bold:true};
    header.format.horizontalAlignment='center';
    header.format.rowHeight=14;
    t.widths.forEach((w,i)=>{get(col(i)+'5').format.columnWidth=w;});
    const body=get('B6:'+end+(5+n));
    body.values=rows.map(r=>r.map((x,j)=> t.fields[j]==='裁判日期'&&x ?new Date(x+'T00:00:00Z'):clean(x)));
    body.format.wrapText=true;
    if(t.name==='文书目录')get('G6:G'+(5+n)).setNumberFormat('yyyy-mm-dd');
    if(t.name==='金额变化'){
      get('G6:G'+(n+5)).formulas=rows.map((r,j)=>['=F'+(j+6)+'-E'+(j+6)]);
      get('E6:G'+(n+5)).setNumberFormat('#,##0.00;[Red](#,##0.00);0.00');
      get('E6:G'+(n+5)).format.horizontalAlignment='right';
    }
    rows.forEach((r,j)=>{
      const row=get('B'+(6+j)+':'+end+(6+j));
      const lc=Math.max(1,...r.map((s,i)=>String(s??'').split('\n').reduce((acc,line)=>acc+Math.max(1,Math.ceil([...line].reduce((sum,a)=>sum+(/[\x00-\x7F]/.test(a)?1.04:2.15),0)/(t.widths[i]-2))),0)));
      if(j%2)row.format.fill='#F2F7FA';
      row.format.rowHeight=lc===1?14:Math.min(405,lc*15.5+3);
    });
    sh.freezePanes.freezeRows(5);
    sh.freezePanes.freezeColumns(2);
  }
  wb.recalculate();
  for(const t of book.tabs){
    const a=await wb.inspect({kind:'region',sheetId:t.name,range:'B5:G8',maxChars:800});
    if(!a.ndjson)throw new Error('缺失表格区域 '+t.name);
    if(process.env.ANMAI_PREVIEW){
      const png=await wb.render({sheetName:t.name,range:'A1:'+col(t.fields.length-1)+Math.min(10,t.rows.length+5),scale:0.8,format:'png'});
      await fs.writeFile(path.join(process.env.ANMAI_PREVIEW,book.file.slice(0,2)+t.name+'.png'),new Uint8Array(await png.arrayBuffer()));
    }
  }
  const errors=await wb.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:20}});
  if(/#REF!|#VALUE!|#DIV\/0!/.test(errors.ndjson))throw new Error('检查表格公式');
  const file=await SpreadsheetFile.exportXlsx(wb);
  await file.save(path.join(out,book.file));
}
