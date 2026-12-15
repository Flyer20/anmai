"""Local extraction, source anchors and candidate discovery for Chinese judgments."""
import collections
import hashlib
import io
import itertools
import json
from pathlib import Path
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

SUPPORTED = {".txt", ".md", ".docx", ".pdf", ".png", ".jpg", ".jpeg", ".bmp"}
DOCKET = re.compile(r"[(〔\[]([12]\d{3})[)〕\]]([\u3400-\u9fffA-Za-z0-9]{1,20}?)(\d{1,10})号")
AMOUNT = re.compile(r"(?<![\d.])\d[\d,]*(?:\.\d+)?(?:亿|万)?元")
DATE = re.compile(r"(?:19|20)\d{2}年\d{1,2}月\d{1,2}日|[一二〇零○ＯO0三四五六七八九]{4}年[一二三四五六七八九十]{1,3}月[一二三四五六七八九十廿]{1,3}日")
PARTY = re.compile(r"(?:^|[。；;,、])(?:原审|一审|二审)?(?:被上诉人|上诉人|原告|被告人?|第三人|再审申请人|申请再审人|被申请人|原公诉机关|公诉机关|申请执行人|被执行人|原审第三人)(?:\([^)]{1,38}\))?[:：]([^,。;、(：:]{2,52})")
CUES = re.compile(r"上诉请求|答辩|辩称|诉称|述称|起诉请求|证据|采信|查明|[本原一二]审?法?院认为|判决如下|裁定如下|维持|撤销|改判|变更|发回|本院认定|不予认定|本院确认|生效判决")
RULING = re.compile(r"(?:判决|裁定|决定|调解)书")
DOCX_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def normalized(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s)).replace("﹝", "[").replace("﹞", "]")


def dockets(s):
    return list(dict.fromkeys(f"（{m[1]}）{m[2]}{m[3]}号" for m in DOCKET.finditer(normalized(s))
                              if re.search("民|刑|行|执|知|商|赔|再|申|监|破|仲|字|抗|保|非诉", m[2])))


def decode_text(raw):
    for encoding in (["utf-16"] if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else ["utf-8-sig", "gb18030"]):
        try:
            text = raw.decode(encoding)
            if "\x00" not in text:
                return text
        except UnicodeError:
            pass
    raise ValueError("无法识别文本编码，请另存为 UTF-8")


def docx_blocks(raw, warnings):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        info = z.getinfo("word/document.xml")
        if info.file_size > 64_000_000:
            raise ValueError("Word 正文过大，请拆分")
        root = ET.fromstring(z.read(info))
        if any(n.startswith("word/media/") for n in z.namelist()):
            warnings.append("Word 含图像，图片内容需对照原件或另存 PDF 后识别")
        if any(el.tag == DOCX_NS + "del" for el in root.iter()):
            warnings.append("Word 含修订，仅读取当前正文，请核定版本")
        for i, p in enumerate(root.iter(DOCX_NS + "p"), 1):
            words = [el.text or "" for el in p.iter(DOCX_NS + "t")]
            yield f"段{i}", "".join(words), False


def ocr(raw):
    """Use local ONNX weights."""
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        raise RuntimeError("中文 OCR 不可用，请配置本机中文 OCR 或 rapidocr_onnxruntime") from None
    if not hasattr(ocr, "engine"):
        ocr.engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
    lines, _ = ocr.engine(raw)
    return "\n".join(row[1] for row in lines or [])


def blocks(raw, suffix, mode, warnings):
    if suffix in (".txt", ".md"):
        for i, line in enumerate(decode_text(raw).splitlines(), 1):
            yield f"行{i}", line, False
    elif suffix == ".docx":
        yield from docx_blocks(raw, warnings)
    elif suffix == ".pdf":
        try:
            import fitz
        except ImportError:
            raise RuntimeError("PDF 需要 PyMuPDF，请选择已安装它的 Python") from None
        with fitz.open(stream=raw, filetype="pdf") as pdf:
            if pdf.needs_pass:
                raise ValueError("PDF 加密，请提供可读副本")
            for i, page in enumerate(pdf, 1):
                try:
                    original = page.get_text("text", sort=True)
                    sparse = len(re.findall(r"[\u3400-\u9fff\d]", original)) < 28
                    corrupt = original.count("\ufffd") > 3
                    scanned = any(img[2] > 320 and img[3] > 320 for img in page.get_images())
                    use_ocr = mode == "always" or (mode == "auto" and (corrupt or (sparse and scanned)))
                    text = original
                    used = False
                    if use_ocr:
                        zoom = min(2.6, 3200 / max(page.rect.width, page.rect.height))
                        try:
                            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                            recognized = ocr(pix.tobytes("png"))
                            if recognized.strip():
                                text, used = recognized, True
                            else:
                                warnings.append(f"第{i}页 OCR 无结果")
                        except Exception as exc:
                            warnings.append(f"第{i}页 OCR 失败，保留文字层。{exc}")
                    if not text.strip() or (not used and ((sparse and scanned) or corrupt)):
                        warnings.append(f"第{i}页空白、缺字或未充分识别")
                    for part in re.split(r"\n\s*\n", text):
                        yield f"第{i}页", part, used
                except Exception as exc:
                    warnings.append(f"第{i}页读取失败。{exc}")
    elif mode != "never":
        yield "图片", ocr(raw), True
    else:
        raise ValueError("此文件需启用 OCR")


def pieces(text):
    """Keep verbatim snippets including punctuation; do not split decimal points."""
    text = text.strip()
    while len(text) > 460:
        cut = max(text.rfind(c, 160, 460) for c in "。；！？\n")
        if cut < 0:
            cut = max(text.rfind(c, 160, 460) for c in "，、")
        cut = cut + 1 if cut >= 0 else 460
        yield text[:cut]
        text = text[cut:]
    if text.strip():
        yield text


def extract(path, raw, docid, mode):
    warnings, units = [], []
    for place, content, scan in blocks(raw, path.suffix.lower(), mode, warnings):
        for part in pieces(content):
            line = normalized(part)
            if not line:
                continue
            units.append(dict(id=f"{docid}.{len(units)+1}", place=place, text=part,
                              ocr=scan, cues=list(dict.fromkeys(CUES.findall(line))),
                              numbers=dockets(line), amounts=AMOUNT.findall(line),
                              dates=DATE.findall(line)))
    if not units:
        raise ValueError("无可读正文。" + " ".join(warnings))
    if any(u["ocr"] for u in units):
        warnings.append("含 OCR 段落，请对照原图复核名称、案号、数字与否定词")
    header = normalized("".join(u["text"] for u in units[:12]))[:520]
    title = RULING.search(header)
    near = header[title.end():] if title else header
    first = DOCKET.match(near.lstrip("：:"))
    number = next(iter(dockets(first[0])), "") if first else ""
    if not number:
        warnings.append("未能在标题后确定本件案号，须核对原件")
    parties = []
    for u in units:
        for line in u["text"].splitlines():
            for match in PARTY.finditer(normalized(line)):
                parties.append([match[1], u["id"]])
    dates = [d for u in units[-12:] for d in u["dates"]]
    return dict(id=docid, name=path.name, sha256=hashlib.sha256(raw).hexdigest(),
                number=number, date_hint=dates[-1] if dates else "", parties=parties,
                warnings=warnings, units=units)


def candidates(docs):
    index = collections.defaultdict(dict)
    for d in docs:
        key = d["id"]
        for name, anchor in d["parties"]:
            if len(name) >= 4 and "某" not in name and "×" not in name:
                index["主体", name][key] = anchor
        for u in d["units"]:
            for number in u["numbers"]:
                index["案号", number].setdefault(key, u["id"])
            for amount in u["amounts"]:
                if len(amount) >= 5:
                    index["金额", amount].setdefault(key, u["id"])
            for token in re.findall(r"(?<![A-Za-z0-9])[A-Za-z]{1,10}[-\d][\w/-]{3,35}", normalized(u["text"]), re.ASCII):
                index["编号", token].setdefault(key, u["id"])
    pairs = collections.defaultdict(list)
    for (kind, value), anchors in index.items():
        if len(anchors) > 24 and kind == "金额":
            continue
        for a, b in itertools.combinations(sorted(anchors), 2):
            pairs[a,b].append([kind, value, anchors[a], anchors[b]])
    return [{"docs": list(pair), "match": hits} for pair, hits in pairs.items()]


def build(inputs, out, mode):
    paths = set()
    for source in inputs:
        if source.is_dir():
            if out.resolve().is_relative_to(source.resolve()):
                raise ValueError("输出目录应设在输入目录外，防止复读报告")
            paths.update(p for p in source.rglob("*") if p.is_file() and not p.is_symlink()
                         and not p.name.startswith(("~$", ".")))
        else:
            paths.add(source)
    seen, docs, skipped, errors = {}, [], [], []
    for path in sorted(paths, key=lambda p: str(p).casefold()):
        if path.suffix.lower() not in SUPPORTED:
            skipped.append([path.name, "格式未支持"])
            continue
        try:
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if digest in seen:
                skipped.append([path.name, "字节相同 " + seen[digest]])
                continue
            doc = extract(path, raw, f"D{len(docs)+1:02}", mode)
            docs.append(doc)
            seen[digest] = doc["id"]
        except Exception as exc:
            errors.append([path.name, str(exc)])
    if not docs:
        raise ValueError("未取得可读文书 " + json.dumps(errors + skipped, ensure_ascii=False))
    return dict(documents=docs, candidates=candidates(docs), skipped=skipped, errors=errors)
