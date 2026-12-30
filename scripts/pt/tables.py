"""Read spreadsheets, documents and text without third-party packages."""
import csv
import io
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

NUM = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")
SHEET_EXT = {".xlsx", ".xlsm", ".csv", ".tsv"}
TEXT_EXT = {".tex", ".md", ".txt", ".docx", ".pdf", ".html", ".htm"}
MAX_CELLS = 3_000_000
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def is_num(s):
    return bool(s) and bool(NUM.match(s))


def col_name(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def col_index(ref):
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return n - 1


class Sheet:
    def __init__(self, file, name, rows, formulas=()):
        self.file, self.name, self.rows, self.formulas = file, name, rows, set(formulas)

    def label(self):
        return "%s〔%s〕" % (self.file, self.name) if self.name else self.file


def _xlsx(path, label):
    with zipfile.ZipFile(path) as z:
        def elements(name):
            with z.open(name) as stream:
                yield from ET.iterparse(stream)

        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            for _, el in elements("xl/sharedStrings.xml"):
                if el.tag == S + "si":
                    shared.append("".join(t.text or "" for t in el.iter(S + "t")))
                    el.clear()
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        cells = 0
        for sh in ET.fromstring(z.read("xl/workbook.xml")).iter(S + "sheet"):
            target = rels.get(sh.get(R + "id"), "")
            target = target.lstrip("/") if target.startswith("/") else "xl/" + target
            if target not in names or "worksheets" not in target:
                continue
            rows, formulas = [], []
            for _, el in elements(target):
                if el.tag != S + "row":
                    continue
                ri = int(el.get("r") or len(rows) + 1) - 1
                if ri > len(rows) + 100_000:
                    break
                while len(rows) <= ri:
                    rows.append([])
                row = rows[ri]
                for c in el.iter(S + "c"):
                    ci = col_index(c.get("r")) if c.get("r") else len(row)
                    v, t = c.find(S + "v"), c.get("t")
                    if t == "s" and v is not None and v.text:
                        val = shared[int(v.text)]
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter(S + "t"))
                    else:
                        val = v.text if v is not None and v.text else ""
                    if len(row) <= ci:
                        row.extend([""] * (ci + 1 - len(row)))
                    row[ci] = val.strip()
                    if c.find(S + "f") is not None:
                        formulas.append((ri, ci))
                    cells += 1
                el.clear()
                if cells > MAX_CELLS:
                    raise ValueError("单元格超过 %d，未扫描完" % MAX_CELLS)
            yield Sheet(label, sh.get("name"), rows, formulas)


def read_text_file(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass


def _csv(path, label):
    text = read_text_file(path)
    head = text[:4000]
    delim = "\t" if Path(path).suffix == ".tsv" or head.count("\t") > head.count(",") else (";" if head.count(";") > head.count(",") else ",")
    yield Sheet(label, "", [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim)])


def load_sheets(path, label=None):
    label = label or str(path)
    return list(_xlsx(path, label) if Path(path).suffix.lower() in (".xlsx", ".xlsm") else _csv(path, label))


# ---------------------------------------------------------------- documents
def _strip_tex(t):
    t = re.sub(r"(?<!\\)%.*", "", t)
    return t


def tex_source(path, seen=None, allowed=None, problems=None):
    """A .tex file with its \\input and \\include files spliced in."""
    path, seen = Path(path).resolve(), seen or set()
    if allowed is not None and path not in allowed:
        if problems is not None:
            problems.append("TeX 引入文件未在清单内，已跳过：" + path.name)
        return ""
    if path in seen or not path.exists():
        return ""
    seen.add(path)

    def sub(m):
        p = path.parent / m.group(1).strip()
        return tex_source(p if p.suffix else p.with_suffix(".tex"), seen, allowed, problems)
    return re.sub(r"\\(?:input|include)\{([^}]+)\}", sub, _strip_tex(read_text_file(path)))


def _skip_args(s):
    """Drop the [pos], {width} and {column spec} arguments that open a tabular, braces balanced."""
    while True:
        s = s.lstrip()
        if s[:1] == "[" and "]" in s:
            s = s[s.index("]") + 1:]
        elif s[:1] == "{":
            depth = 0
            for i, ch in enumerate(s):
                depth += {"{": 1, "}": -1}.get(ch, 0)
                if not depth:
                    break
            s = s[i + 1:]
        else:
            return s


def _tex_cell(c):
    c = re.sub(r"\\(?:textbf|textit|emph|underline|mathbf|mathrm|text|bm|best|second)\s*\{([^{}]*)\}", r"\1", c)
    c = re.sub(r"\\multi(?:column|row)\{[^}]*\}\{[^}]*\}\{([^{}]*)\}", r"\1", c)
    c = re.sub(r"\\(?:hline|toprule|midrule|bottomrule|cline\{[^}]*\}|cmidrule(?:\([^)]*\))?\{[^}]*\}|centering|small)", "", c)
    c = c.replace("\\%", "%").replace("$", "").replace("\\pm", "±").replace("\\,", "").replace("~", " ")
    return re.sub(r"[{}]", "", c).strip()


def read_document(path, allowed=None, problems=None):
    """(text, tables) where tables is a list of (name, rows). Raises RuntimeError when a PDF cannot be read here."""
    path = Path(path)
    ext = path.suffix.lower()
    tables = []
    if ext == ".docx":
        with zipfile.ZipFile(path) as z:
            root = ET.parse(z.open("word/document.xml")).getroot()
        for i, tb in enumerate(root.iter(W + "tbl"), 1):
            rows = []
            for tr in tb.iter(W + "tr"):
                row = []
                for tc in tr.findall(W + "tc"):
                    row.append("".join(t.text or "" for t in tc.iter(W + "t")).strip())
                    span = tc.find(W + "tcPr/" + W + "gridSpan")
                    if span is not None:
                        row += [""] * (int(span.get(W + "val")) - 1)
                rows.append(row)
            tables.append(("表%d" % i, rows))
        text = "\n".join("".join(t.text or "" for t in p.iter(W + "t")) for p in root.iter(W + "p"))
        return text, tables
    if ext == ".pdf":
        return _pdf_text(path), []
    if ext == ".tex":
        text = tex_source(path, allowed=allowed, problems=problems)
        for i, m in enumerate(re.finditer(r"\\begin\{(tabular[x*]?|longtable)\}([\s\S]*?)\\end\{\1\}", text), 1):
            rows = [[_tex_cell(c) for c in re.split(r"(?<!\\)&", r)] for r in re.split(r"\\\\", _skip_args(m.group(2)))]
            tables.append(("tabular%d" % i, [r for r in rows if any(r)]))
        return text, tables
    text = re.sub(r"<!--[\s\S]*?-->", " ", read_text_file(path))
    if ext in (".html", ".htm"):
        text = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", text)
        text = re.sub(r"<[^>]+>", " ", text)
    block = []
    for line in text.splitlines() + [""]:
        if line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not all(re.match(r"^:?-*:?$", c) for c in cells):
                block.append(cells)
        elif block:
            tables.append(("表%d" % (len(tables) + 1), block))
            block = []
    return text, tables


def _pdf_text(path):
    if shutil.which("pdftotext"):
        r = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True)
        if r.returncode == 0:
            return r.stdout.decode("utf-8", "replace")
    for mod in ("pymupdf", "fitz", "pypdf"):
        try:
            lib = __import__(mod)
        except ImportError:
            continue
        if mod == "pypdf":
            return "\f".join(p.extract_text() or "" for p in lib.PdfReader(str(path)).pages)
        return "\f".join(p.get_text() for p in lib.open(str(path)))
    raise RuntimeError("本机没有 PDF 文本工具：请直接阅读 PDF，把正文存到 .paper-tiger/text/*.md、表格存到 .paper-tiger/tables/*.csv，再跑一次 poke")


def notebook_cells(path):
    try:
        nb = json.loads(read_text_file(path))
    except ValueError:
        return []
    return [c for c in nb.get("cells", []) if c.get("cell_type") == "code"]


def decimals_of(v):
    """Decimal places actually used by a float, ignoring binary noise past 12 significant digits."""
    s = "%.12g" % v
    if "e" in s:
        m, e = s.split("e")
        return max(0, (len(m.split(".")[1]) if "." in m else 0) - int(e))
    return len(s.split(".")[1]) if "." in s else 0
