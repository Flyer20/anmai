"""Exact RMB extraction and optional reconciliation of explicitly selected components."""
import re
from decimal import Decimal
from ingest import normalized

DIGITS="零壹贰叁肆伍陆柒捌玖"
UNITS={"拾":10,"佰":100,"仟":1000,"万":10000,"亿":100000000}
UPPER=r"[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+[元圆](?:整|正|(?:[零壹贰叁肆伍陆柒捌玖]角)?零?[零壹贰叁肆伍陆柒捌玖]分|[零壹贰叁肆伍陆柒捌玖]角)?"
ARABIC=r"(?<![\d.])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?[万亿]?元"
MONEY=re.compile(ARABIC+"|"+UPPER)
def yuan(token):
    t=normalized(token)
    if not MONEY.fullmatch(t):
        raise ValueError("请照录完整人民币金额 "+t)
    if t[0].isdigit():
        return Decimal(t.rstrip("万元亿").replace(",",""))*(10**8 if "亿" in t else 10000 if "万" in t else 1)
    integer,fen=re.split("[元圆]",t)
    total=section=n=0
    for c in integer:
        if c in DIGITS:
            n=DIGITS.index(c)
        elif c in "拾佰仟":
            section+=(n or 1)*UNITS[c]
            n=0
        elif c=="万":
            section=(section+n)*10000
            n=0
        else:
            total=(total+section+n)*100000000
            section=n=0
    number=Decimal(total+section+n)
    for v,unit in re.findall(r"(.)([角分])",fen):
        number+=Decimal(DIGITS.index(v))/(10 if unit=="角" else 100)
    return number


def amounts(text):
    return [m.group() for m in MONEY.finditer(normalized(text))]


def item_amount(i):
    token=normalized(i["money"])
    text=normalized(i['quote'])
    if token not in amounts(text):
        raise ValueError("金额须逐字出自引文 "+i['at'])
    if re.search(r"外币|美元|欧元|港元|日元|澳元|韩元|新台币|美金|港币|新加坡元|英镑|负\d|[-−]\d+(?:\.\d+)?[亿万]?元",text):
        raise ValueError("外币或负数请用文字核对 "+i['at'])
    return yuan(token)


def verify_item(k,i):
    text=normalized(i["quote"])
    raw={yuan(x) for x in amounts(text)}
    summary={yuan(x) for x in amounts(i["value"])}
    if summary-raw:
        raise ValueError(k+" 摘要所述金额未在引文出现")
    if i.get('money') and summary and item_amount(i) not in summary:
        raise ValueError(k+" 摘要缺少指定金额")
    if re.search(r"不予采信|未予采信|不予认可|不予采纳|不予支持|不采用|不予认定|未予认定",text) and re.fullmatch(
        r"(?:本院|法院)?(?:予以|已经|明确|已)?(?:采用|采信|认可|支持|认定|采纳)[。！]?",normalized(i["value"])):
        raise ValueError(k+" 摘要极性与原文不一致")


def reconciliation(items,rows):
    result=[]
    for row in rows:
        parts=row.get('plus',[])+row.get('minus',[])
        expected=row['expected']
        if not row.get('plus') or not row.get('why') or len(set(parts+[expected]))!=len(parts)+1:
            raise ValueError("勾稽须列明依据，且各金额不得重复使用")
        if any(items[k]['role']!='本院' for k in parts+[expected]):
            raise ValueError("勾稽限法院直接认定的数值")
        if len({items[k]['at'].split('.')[0] for k in parts+[expected]})!=1:
            raise ValueError("同一等式不可混用不同文书的金额")
        net=sum(item_amount(items[k]) for k in row['plus'])-sum(item_amount(items[k]) for k in row.get('minus',[]))
        given=item_amount(items[expected])
        result.append(dict(**row,net=str(net),given=str(given),gap=str(net-given)))
    return result
