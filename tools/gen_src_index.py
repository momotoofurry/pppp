"""Write src/INDEX.md: every source file under src/ with its last commit date and first doc line, split into
R21 mainline vs history/other. Regenerate after adding or retiring files:

    python3 tools/gen_src_index.py

R21 mainline = the file name contains 'r21', or its name is mentioned in the current R21 documents
(README.md, ARCHITECTURE.md, docs/design/PROBLEM_DEFINITION_R21.md, results/tnsre_r21/*.md,
lab_kit/SOP_Kinova_R21.md), plus their tests and the headers of their .c files. Python modules the mainline
imports (transitively) are listed apart as R21 dependencies. Nothing is moved: files keep their paths because scripts import each other
and report.md cites them."""
import ast
import glob
import os
import re
import subprocess

REPO = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
OUT = os.path.join(REPO, 'src', 'INDEX.md')
EXTS = ('.py', '.c', '.h', '.cs', '.sh', '.ps1', '.bat')
R21_DOCS = ['README.md', 'ARCHITECTURE.md', 'docs/design/PROBLEM_DEFINITION_R21.md',
            'lab_kit/SOP_Kinova_R21.md'] + sorted(glob.glob('results/tnsre_r21/*.md', root_dir=REPO))


def git(*args):
    return subprocess.run(['git', '-C', REPO, *args], check=True, capture_output=True, text=True).stdout


def tracked_files():
    files = [f for f in git('ls-files', 'src').splitlines()
             if f.endswith(EXTS) and '/cmsis/' not in f and f != 'src/INDEX.md']
    return sorted(files)


def last_dates():
    """path -> YYYY-MM-DD of its last commit (one git log pass)"""
    dates, cur = {}, None
    for line in git('log', '--format=@%ad', '--date=short', '--name-only', '--', 'src').splitlines():
        if line.startswith('@'):
            cur = line[1:]
        elif line and line not in dates:
            dates[line] = cur
    return dates


def first_doc_line(path):
    full = os.path.join(REPO, path)
    try:
        text = open(full, encoding='utf-8', errors='replace').read()
    except OSError:
        return ''
    doc = ''
    if path.endswith('.py'):
        try:
            doc = ast.get_docstring(ast.parse(text)) or ''
        except SyntaxError:
            doc = ''
    if not doc:
        for line in text.splitlines()[:15]:
            s = line.strip()
            if s.startswith('#!') or not s:
                continue
            m = re.match(r'^(?://+|/\*+|\*|#+|rem\s|::|<#)\s*(.*?)\s*(?:\*/)?$', s, re.I)
            if m and m.group(1) and not m.group(1).startswith('-*-'):
                doc = m.group(1)
                break
            if not m:
                break
    line = next((x.strip() for x in doc.splitlines() if x.strip()), '')
    line = line.replace('|', '\\|')
    return line if len(line) <= 110 else line[:107] + '...'


def imported_modules(path):
    try:
        tree = ast.parse(open(os.path.join(REPO, path), encoding='utf-8', errors='replace').read())
    except (OSError, SyntaxError):
        return set()
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name.split('.')[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            mods.add(node.module.split('.')[0])
    return mods


def main():
    files = tracked_files()
    dates = last_dates()
    corpus = ''
    for d in R21_DOCS:
        p = os.path.join(REPO, d)
        if os.path.exists(p):
            corpus += open(p, encoding='utf-8', errors='replace').read()
    main = set()
    for f in files:
        base = os.path.basename(f)
        if 'r21' in base.lower() or re.search(r'(?<![\w.])' + re.escape(base) + r'(?![\w])', corpus):
            main.add(f)
    # tests of mainline modules (test_<m>*.py, <m>_test*.py) and headers of mainline .c files are mainline too
    stems = {os.path.basename(f)[:-3] for f in main if f.endswith('.py')}
    for f in files:
        b = os.path.basename(f)
        if b.endswith('.py') and any(b.startswith(f'test_{m}') or b.startswith(f'{m}_test') for m in stems):
            main.add(f)
    for f in list(main):
        if f.endswith('.c') and f[:-2] + '.h' in files:
            main.add(f[:-2] + '.h')
    # Python modules the mainline imports (transitively): needed to run it, listed apart
    by_mod = {}
    for f in files:
        if f.endswith('.py'):
            by_mod.setdefault(os.path.basename(f)[:-3], []).append(f)
    deps, todo = set(), [f for f in main if f.endswith('.py')]
    while todo:
        for mod in imported_modules(todo.pop()):
            for g in by_mod.get(mod, []):
                if g not in main and g not in deps:
                    deps.add(g)
                    todo.append(g)
    dstems = {os.path.basename(f)[:-3] for f in deps}
    for f in files:
        b = os.path.basename(f)
        if f not in main and b.endswith('.py') and any(b.startswith(f'test_{m}') or b.startswith(f'{m}_test') for m in dstems):
            deps.add(f)
    mains = [f for f in files if f in main]
    depl = [f for f in files if f in deps]
    others = [f for f in files if f not in main and f not in deps]

    def table(rows):
        rows = sorted(rows, key=lambda f: (os.path.dirname(f), -int((dates.get(f) or '0000-00-00').replace('-', '')), f))
        out, cur = [], None
        for f in rows:
            d = os.path.dirname(f)
            if d != cur:
                out += ['', f'### `{d}/`', '', '| 檔案 | 最後修改 | 說明（檔頭第一行） |', '| :--- | :---: | :--- |']
                cur = d
            out.append(f'| `{os.path.basename(f)}` | {dates.get(f, "")} | {first_doc_line(f)} |')
        return out

    lines = ['# src/ 檔案索引（自動產生，請勿手改）', '',
             '由 `python3 tools/gen_src_index.py` 產生。檔案一律不搬動（腳本彼此 import，`report.md` 也引用這些路徑）；',
             '這份索引只標出哪些屬於現行 R21 主線。', '',
             '- **R21 主線**：檔名含 `r21`，或在 `README.md`、`ARCHITECTURE.md`、`docs/design/PROBLEM_DEFINITION_R21.md`、'
             '`results/tnsre_r21/*.md`、`lab_kit/SOP_Kinova_R21.md` 中被提到，以及它們的測試檔與 `.c` 對應的 `.h`。',
             '- **R21 依賴的模組**：主線程式 import（遞移）的模組與其測試，例如 `profile_guard.py`、`scenes.py` 與部分早期分析模組；刪掉或改動會影響主線。',
             '- **歷史／其他**：早期隨機森林、收縮 LDA、S7／R20 自我測試、模擬與探索腳本；保留供重現 `report.md` 的結果。',
             f'- 共 {len(files)} 個檔案：R21 主線 {len(mains)}、R21 依賴 {len(depl)}、歷史／其他 {len(others)}。'
             '同一資料夾內依最後修改日期由新到舊。', '',
             '## R21 主線'] + table(mains) + ['', '## R21 依賴的模組'] + table(depl) + ['', '## 歷史／其他'] + table(others) + ['']
    with open(OUT, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('\n'.join(lines))
    print(f'{os.path.relpath(OUT, REPO)}: {len(files)} files ({len(mains)} R21, {len(depl)} R21 deps, {len(others)} other)')


if __name__ == '__main__':
    main()
