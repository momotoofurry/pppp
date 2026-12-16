"""Unit tests for src/assist/profile_guard.py (t1_r21 SHA-256, CLI guard, ROS 2 start/end node/topic audit)."""
import os
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import profile_guard as PG  # noqa: E402


class _FakeNode:
    def __init__(self, nodes, pubs):
        self._nodes = nodes
        self._pubs = pubs

    def get_node_names_and_namespaces(self):
        return self._nodes

    def count_publishers(self, topic):
        return self._pubs.get(topic, 0)


def _base_args(**kw):
    d = dict(
        scene='3obj', lock_rule='none', level=0.0, grip='stop', grip_check=False,
        deadman=1.0, label_classes='dirs', labeler='legacy',
        dual_rate=False, imu_clutch=False, auto_grasp_pose=False, ux_v3=False,
    )
    d.update(kw)
    return SimpleNamespace(**d)


def test_load_yaml_and_cli_isolation():
    cfg, sha, path = PG.load_profile_yaml()
    assert cfg['profile'] == 't1_r21'
    assert cfg['scene'] == 'lab_kit/tabletop_scene.json' and len(cfg['scene_sha256']) == 64
    assert cfg['conf_sm']['min_core'] == 3
    assert cfg['conf_sm']['max_events_per_class'] == 8
    assert len(sha) == 64

    # Forbidden flag must raise RuntimeError
    for flag in ('dual_rate', 'imu_clutch', 'auto_grasp_pose', 'ux_v3'):
        a = _base_args(**{flag: True})
        try:
            PG.enforce_t1_profile(a, cfg, allow_dirty=True)
            raise AssertionError(f'Expected RuntimeError for {flag}')
        except RuntimeError:
            pass

    # Clean args get locked to frozen YAML values
    a = _base_args()
    PG.enforce_t1_profile(a, cfg, allow_dirty=True)
    assert a.scene == 'lab_kit/tabletop_scene.json' and a.grip == 'gripper' and a.grip_check is True
    assert a.label_classes == 'active' and a.labeler == 'conf_sm'
    print(f'[PASS] test_load_yaml_and_cli_isolation (sha256={sha[:12]}...)')


def test_ros_graph_audit():
    cfg, _, _ = PG.load_profile_yaml()
    clean_node = _FakeNode([('assist_demo', '/'), ('controller_manager', '/')], {'/assist_world/objects': 0, '/llm_prior': 0})
    r1 = PG.audit_ros_graph(clean_node, cfg, phase='start')
    assert r1['ok'] is True

    # Unauthorized vision node -> RuntimeError
    bad_node = _FakeNode([('assist_demo', '/'), ('vision_depth_cluster', '/')], {'/assist_world/objects': 0})
    try:
        PG.audit_ros_graph(bad_node, cfg, phase='start')
        raise AssertionError('Expected RuntimeError for vision_depth_cluster')
    except RuntimeError:
        pass

    # Mid-session publisher started on /llm_prior -> caught at phase='end'!
    bad_pub = _FakeNode([('assist_demo', '/')], {'/llm_prior': 1})
    try:
        PG.audit_ros_graph(bad_pub, cfg, phase='end')
        raise AssertionError('Expected RuntimeError for /llm_prior publisher at end')
    except RuntimeError:
        pass
    print('[PASS] test_ros_graph_audit')


if __name__ == '__main__':
    test_load_yaml_and_cli_isolation()
    test_ros_graph_audit()
    print('PROFILE_GUARD ALL OK')
