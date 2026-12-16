"""Every command in lab_kit/SOP_Kinova_R21.md must still match the code: the scripts exist, every --flag the SOP
passes is one the program accepts, and every repo path / link the SOP names exists. Catches the SOP drifting
away from the code (the 2026-12-17 review found three such drifts).
python3 src/pc/test_sop_commands.py"""
import os
import re
import sys

REPO = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
SOP = os.path.join(REPO, 'lab_kit', 'SOP_Kinova_R21.md')
EXE_SRC = {'TrignoBridge.exe': 'src/pc/TrignoBridge.cs', 'TaskScreen.exe': 'src/pc/TaskScreen.cs'}
# files the SOP tells the operator to create (not in git by design)
CREATED_BY_SOP = {'lab_kit/lab_scene.json'}

ok = True


def check(name, cond):
    global ok
    print(('ok   ' if cond else 'FAIL ') + name)
    ok &= bool(cond)


def code_commands(text):
    """-> list of command lines from ``` blocks, with backslash continuations joined"""
    cmds = []
    for block in re.findall(r'```[a-z]*\n(.*?)```', text, re.S):
        cur = ''
        for line in block.splitlines():
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            s = s.split('  #')[0].rstrip()
            if s.endswith('\\'):
                cur += s[:-1] + ' '
                continue
            cmds.append((cur + s).strip())
            cur = ''
    return cmds


def flags(cmd):
    return sorted(set(re.findall(r'(?<![\w-])(--[a-z][a-z0-9-]*)', cmd)))


def read(rel):
    return open(os.path.join(REPO, rel), encoding='utf-8', errors='replace').read()


def main():
    text = open(SOP, encoding='utf-8').read()
    cmds = code_commands(text)
    n_py = n_exe = 0
    for cmd in cmds:
        m = re.match(r'^python3?\s+(\S+\.py)\b(.*)$', cmd)
        if m:
            n_py += 1
            rel = m.group(1).replace('\\', '/')
            exists = os.path.exists(os.path.join(REPO, rel))
            check(f'{rel} exists', exists)
            if exists:
                src = read(rel)
                for fl in flags(m.group(2)):
                    check(f'{rel} accepts {fl}', re.search(r"""['"]""" + re.escape(fl) + r"""['"]""", src) is not None)
            continue
        m = re.search(r'(TrignoBridge\.exe|TaskScreen\.exe)\b(.*)$', cmd)
        if m and 'csc.exe' not in cmd:
            n_exe += 1
            rel = EXE_SRC[m.group(1)]
            if m.group(1) == 'TrignoBridge.exe' and m.group(2).lstrip().startswith('run'):
                check('TrignoBridge run has --slots (board uses ch1-4 only)', '--slots' in m.group(2))
            src = read(rel)
            for fl in flags(m.group(2)):
                name = fl[2:]
                check(f'{m.group(1)} accepts {fl}',
                      re.search(r'\b(?:Get|D)\((?:\w+,\s*)?"' + re.escape(name) + r'"', src) is not None)
    check(f'SOP has python commands ({n_py}) and exe commands ({n_exe})', n_py >= 8 and n_exe >= 3)

    paths = set(re.findall(r'(?<![\w/.<])((?:src|lab_kit|results|docs|firmware|tools)/[\w./\-]+\.\w+)', text))
    for p in sorted(paths):
        if '<' in p or p in CREATED_BY_SOP:
            continue
        check(f'path {p} exists', os.path.exists(os.path.join(REPO, p)))
    for link in sorted(set(re.findall(r'\]\(([^)#\s]+)\)', text))):
        if '://' in link:
            continue
        check(f'link {link} resolves', os.path.exists(os.path.normpath(os.path.join(os.path.dirname(SOP), link))))

    # the frozen profile the SOP names must exist and point at a scene file that exists
    prof = read('src/assist/profiles/t1_r21.yaml')
    scene = re.search(r'^scene:\s*(\S+)', prof, re.M)
    check('t1_r21.yaml scene file exists', scene is not None and os.path.exists(os.path.join(REPO, scene.group(1))))
    print('ALL OK' if ok else 'SOME FAILED')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
