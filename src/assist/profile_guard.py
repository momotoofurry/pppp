"""Frozen profile loader, SHA-256 manifest builder, git clean-tree guard, and ROS 2 graph auditor.

Enforces hard isolation between:
  - --profile t1_r21         : PREREG_R21 confirmatory study (pure 4-ch S7 sEMG, fixed crowded12,
                               ZERO vision / IMU / LLM nodes or topics).
  - --profile dual_rate_imu  : Modular extension mode (C2 + ImuClutch + LLM prior + PCA depth grasp).
"""
import hashlib
import json
import os
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, '..', '..'))
DEFAULT_T1_YAML = os.path.join(HERE, 'profiles', 't1_r21.yaml')


def _parse_scalar(val: str) -> Any:
    s = val.strip()
    if s.lower() == 'true':
        return True
    if s.lower() == 'false':
        return False
    if s.lower() in ('null', 'none', '~'):
        return None
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    try:
        return int(s, 0) if s.startswith('0x') else int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return s


def _simple_yaml_load(text: str) -> Dict[str, Any]:
    """Minimal stdlib YAML loader for simple nested dicts & lists (fallback when PyYAML absent)."""
    root: Dict[str, Any] = {}
    stack: List[Tuple[int, Any]] = [(-1, root)]
    lines = text.splitlines()
    for idx, raw in enumerate(lines):
        # Strip inline comments outside quotes
        line = raw.split('#', 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(' '))
        stripped = line.strip()
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if stripped.startswith('- '):
            item = _parse_scalar(stripped[2:])
            if isinstance(parent, list):
                parent.append(item)
            else:
                raise ValueError(f'YAML list item without list parent at line {idx + 1}')
            continue
        if ':' not in stripped:
            continue
        k, v = stripped.split(':', 1)
        k = k.strip()
        v = v.strip()
        if v == '':
            # Peek next non-empty line to decide list vs dict
            nxt_is_list = False
            for nxt in lines[idx + 1:]:
                nl = nxt.split('#', 1)[0].strip()
                if nl:
                    nxt_is_list = nl.startswith('- ')
                    break
            child: Any = [] if nxt_is_list else {}
            parent[k] = child
            stack.append((indent, child))
        else:
            parent[k] = _parse_scalar(v)
    return root


def load_profile_yaml(path: Optional[str] = None) -> Tuple[Dict[str, Any], str, str]:
    """Load YAML profile -> (config_dict, sha256_hex, abs_path)."""
    p = os.path.abspath(path or DEFAULT_T1_YAML)
    raw_bytes = open(p, 'rb').read()
    sha = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode('utf-8')
    try:
        import yaml  # type: ignore
        cfg = yaml.safe_load(text)
    except ImportError:
        cfg = _simple_yaml_load(text)
    if not isinstance(cfg, dict):
        raise ValueError(f'Invalid profile YAML: {p}')
    return cfg, sha, p


def git_repo_info(repo_dir: str = REPO) -> Dict[str, Any]:
    """Return git HEAD SHA, branch, and clean-tree flag."""
    def _run(args):
        return subprocess.check_output(['git', '-C', repo_dir] + args, stderr=subprocess.DEVNULL, text=True).strip()
    try:
        head = _run(['rev-parse', 'HEAD'])
        branch = _run(['rev-parse', '--abbrev-ref', 'HEAD'])
        status = _run(['status', '--porcelain'])
        return {'commit': head, 'branch': branch, 'dirty': bool(status), 'status_lines': status.splitlines()[:20]}
    except Exception as e:
        return {'commit': 'unknown', 'branch': 'unknown', 'dirty': True, 'error': str(e)}


def enforce_t1_profile(args, cfg: Dict[str, Any], allow_dirty: bool = False, repo_dir: str = REPO) -> Dict[str, Any]:
    """Hard-enforce PREREG_R21 T1 profile invariants on CLI args & git tree. Raises RuntimeError on violation."""
    violations: List[str] = []
    if getattr(args, 'dual_rate', False):
        violations.append('--dual-rate is forbidden under --profile t1_r21')
    if getattr(args, 'imu_clutch', False):
        violations.append('--imu-clutch is forbidden under --profile t1_r21')
    if getattr(args, 'auto_grasp_pose', False):
        violations.append('--auto-grasp-pose is forbidden under --profile t1_r21')
    if getattr(args, 'ux_v3', False):
        violations.append('--ux-v3 is forbidden under --profile t1_r21')

    git_info = git_repo_info(repo_dir)
    if git_info.get('dirty') and not allow_dirty:
        violations.append('Working tree is dirty (commit changes first or pass --allow-dirty for rehearsal only)')

    if violations:
        raise RuntimeError('PREREG_R21 t1_r21 profile violation:\n  - ' + '\n  - '.join(violations))

    # Lock frozen parameters from YAML (overrides CLI defaults cleanly)
    args.scene = str(cfg.get('scene', 'crowded12'))
    want_scene_sha = str(cfg.get('scene_sha256', '') or '').strip().lower()
    if want_scene_sha:
        sp = args.scene if os.path.isabs(args.scene) else os.path.join(repo_dir, args.scene)
        if not os.path.exists(sp):
            raise RuntimeError(f'PREREG_R21 scene_sha256 configured, but scene file not found: {sp}')
        got_sha = hashlib.sha256(open(sp, 'rb').read()).hexdigest().lower()
        if got_sha != want_scene_sha:
            raise RuntimeError(f'PREREG_R21 scene SHA-256 mismatch for {sp}: got {got_sha}, expected {want_scene_sha}')
    args.lock_rule = str(cfg.get('lock_rule', 'intent'))
    args.level = float(cfg.get('level', 0.6))
    args.grip = str(cfg.get('grip', 'gripper'))
    args.grip_check = bool(cfg.get('grip_check', True))
    args.deadman = float(cfg.get('deadman_s', 0.5))
    args.label_classes = str(cfg.get('label_classes', 'active'))
    args.labeler = 'conf_sm'
    args.dual_rate = False
    args.imu_clutch = False
    args.auto_grasp_pose = False
    args.ux_v3 = False
    return git_info


def audit_ros_graph(node, cfg: Dict[str, Any], phase: str = 'start') -> Dict[str, Any]:
    """Inspect live ROS 2 nodes and topic publishers; raise RuntimeError if forbidden nodes/publishers exist."""
    forb_nodes = [s.lower() for s in cfg.get('forbidden_ros_nodes', [])]
    forb_topics = list(cfg.get('forbidden_ros_topics', []))

    nodes_raw = node.get_node_names_and_namespaces()
    node_names = [f'{ns.rstrip("/")}/{nm}' if ns != '/' else f'/{nm}' for nm, ns in nodes_raw]

    bad_nodes = []
    for full in node_names:
        low = full.lower()
        for pat in forb_nodes:
            if pat in low:
                bad_nodes.append(full)
                break

    bad_topics = []
    for tp in forb_topics:
        try:
            pub_cnt = int(node.count_publishers(tp))
        except Exception:
            pub_cnt = 0
        if pub_cnt > 0:
            bad_topics.append({'topic': tp, 'publishers': pub_cnt})

    report = {
        'phase': phase,
        'unix_ms': round(time.time() * 1000.0, 1),
        'ok': (not bad_nodes and not bad_topics),
        'node_count': len(node_names),
        'bad_nodes': bad_nodes,
        'bad_topics': bad_topics,
    }
    if not report['ok']:
        raise RuntimeError(
            f'PREREG_R21 t1_r21 ROS 2 isolation violation at {phase}: '
            f'forbidden nodes={bad_nodes}, forbidden active topic publishers={bad_topics}'
        )
    return report


def write_manifest(path: str, data: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
