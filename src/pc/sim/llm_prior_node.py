#!/usr/bin/env python3
"""High-level semantic goal prior node powered by Gemini API (Structured JSON Output).

Converts natural-language instructions (Chinese or English, e.g. "把左邊的水瓶放到上層右邊架子")
into Bayesian object & shelf goal priors P_obj, P_shelf for ModeAssist (ux_v3 / assist_ros.py).

Architecture:
  - Upper layer (this node, ~0.5 Hz on user utterance): Gemini API -> semantic goal prior
  - Lower layer (modes.py ux_v3, 10-50 Hz): deterministic 0-collision Bayesian shared autonomy
  - Edge layer (STM32H753 MCU): 4-ch sEMG decoding & self-calibration (human always keeps override)

Safety guarantee:
  - Priors are clamped & smoothed (no 0/1 hard override), so the human sEMG can always override
    the AI prior if Gemini misinterprets an instruction.
  - Zero heavy SDKs required (pure Python stdlib urllib + json). Falls back to deterministic
    offline bilingual parser when GEMINI_API_KEY is unset or network is unavailable.

Usage:
  export GEMINI_API_KEY="your_key_here"
  python3 src/pc/sim/llm_prior_node.py --scene 3obj --obj-labels "水瓶,馬克杯,可樂罐" --udp 127.0.0.1:50555
  python3 src/pc/sim/llm_prior_node.py --text "拿左邊的水瓶放到上層架子" --obj-labels "水瓶,馬克杯,可樂罐"
  python3 src/pc/sim/llm_prior_node.py --self-test
"""
import argparse
import json
import os
import socket
import sys
import urllib.error
import urllib.request
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'assist'))
import scenes as SC  # noqa: E402


def normalize_prior(vec, n, floor=0.04, ceil=0.90):
    """Sanitize and smooth probability vector so human sEMG can always override."""
    arr = np.asarray(vec, dtype=np.float64).reshape(-1)
    if len(arr) != n or not np.isfinite(arr).all() or arr.sum() <= 0:
        return np.full(n, 1.0 / n, dtype=np.float64)
    arr = np.clip(arr, 0.0, None)
    arr = arr / arr.sum()
    arr = np.clip(arr, floor, ceil)
    return arr / arr.sum()


def build_prompt(utterance, obj_names, obj_labels, shelf_names, free_idx):
    obj_desc = []
    for i, on in enumerate(obj_names):
        lbl = f' ({obj_labels[i]})' if i < len(obj_labels) and obj_labels[i] else ''
        obj_desc.append(f'  - obj {i}: located at {on}{lbl}')
    sh_desc = []
    for k, sn in enumerate(shelf_names):
        st = 'EMPTY (valid put-down target)' if k in free_idx else 'occupied'
        sh_desc.append(f'  - shelf {k}: {sn} [{st}]')
    return (
        'You are the high-level semantic intent parser for a contactless laboratory Kinova Gen3 robotic arm.\n'
        'Given the operator utterance and current shelf scene, output Bayesian prior probabilities over '
        f'{len(obj_names)} objects and {len(shelf_names)} shelves.\n'
        'Rules:\n'
        '1. If the user unambiguously specifies one object, give it high probability (~0.80-0.88) and spread the rest.\n'
        '2. If the utterance is ambiguous across k matching objects (e.g. two reagent bottles), split probability (~0.84/k each) across those k candidates so the fast sEMG loop can disambiguate smoothly.\n'
        '3. If the user does NOT mention an object, return a uniform distribution for obj_prior.\n'
        '4. If the user specifies a destination shelf, prefer EMPTY shelves matching the description; otherwise favor EMPTY shelves.\n\n'
        'Objects:\n' + '\n'.join(obj_desc) + '\n\n'
        'Shelves:\n' + '\n'.join(sh_desc) + '\n\n'
        f'User utterance: "{utterance}"\n'
    )


def query_gemini(utterance, obj_names, obj_labels, shelf_names, free_idx, api_key, model='gemini-2.5-flash', timeout=12.0):
    """Call Gemini REST API with Structured JSON Output schema."""
    url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}'
    prompt = build_prompt(utterance, obj_names, obj_labels, shelf_names, free_idx)
    payload = {
        'contents': [{'parts': [{'text': prompt}]}],
        'generationConfig': {
            'temperature': 0.1,
            'responseMimeType': 'application/json',
            'responseSchema': {
                'type': 'OBJECT',
                'properties': {
                    'obj_prior': {'type': 'ARRAY', 'items': {'type': 'NUMBER'}},
                    'shelf_prior': {'type': 'ARRAY', 'items': {'type': 'NUMBER'}},
                    'reason': {'type': 'STRING'},
                },
                'required': ['obj_prior', 'shelf_prior', 'reason'],
            },
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = json.loads(resp.read().decode('utf-8'))
    text = body['candidates'][0]['content']['parts'][0]['text']
    data = json.loads(text)
    po = normalize_prior(data.get('obj_prior', []), len(obj_names))
    ps = normalize_prior(data.get('shelf_prior', []), len(shelf_names))
    return po, ps, str(data.get('reason', '')), f'gemini:{model}'


def fallback_parse(utterance, obj_names, obj_labels, shelf_names, free_idx):
    """Deterministic offline bilingual fallback when GEMINI_API_KEY is absent or offline."""
    u = utterance.lower()
    # Split around destination keywords ("放到", "放去", "put on", "to ")
    src_part, dst_part = u, u
    for sep in ('放到', '放去', '放在', '移到', '擺到', 'put on', 'place on', ' to '):
        if sep in u:
            idx = u.find(sep)
            src_part, dst_part = u[:idx], u[idx:]
            break

    # Score objects
    oscores = np.ones(len(obj_names), dtype=np.float64)
    for i, on in enumerate(obj_names):
        lbl = obj_labels[i].lower() if i < len(obj_labels) else ''
        if lbl and lbl in src_part:
            oscores[i] += 8.0
        for kw, tag in (('左', '左'), ('left', '左'), ('右', '右'), ('right', '右'),
                        ('中', '中'), ('mid', '中'), ('上', '上'), ('upper', '上'), ('下', '下'), ('lower', '下')):
            if kw in src_part and tag in on:
                oscores[i] += 2.5
        for kw, tag in (('左邊', '左邊'), ('左側', '左邊'), ('右邊', '右邊'), ('右側', '右邊')):
            if kw in src_part and tag in on:
                oscores[i] += 4.0
        if f'{i}' in src_part:
            oscores[i] += 5.0

    # Score shelves (prefer empty shelves for put-down)
    sscores = np.array([2.0 if k in free_idx else 0.3 for k in range(len(shelf_names))], dtype=np.float64)
    for k, sn in enumerate(shelf_names):
        for kw, tag in (('左', '左'), ('left', '左'), ('右', '右'), ('right', '右'),
                        ('中', '中'), ('mid', '中'), ('上', '上'), ('upper', '上'), ('top', '上'),
                        ('下', '下'), ('lower', '下'), ('bottom', '下')):
            if kw in dst_part and tag in sn:
                sscores[k] += 4.0

    po = normalize_prior(oscores, len(obj_names))
    ps = normalize_prior(sscores, len(shelf_names))
    return po, ps, 'offline bilingual heuristic fallback', 'offline-fallback'


def parse_utterance(utterance, obj_names, obj_labels, shelf_names, free_idx, model='gemini-2.5-flash'):
    api_key = os.environ.get('GEMINI_API_KEY', '').strip()
    if api_key:
        try:
            return query_gemini(utterance, obj_names, obj_labels, shelf_names, free_idx, api_key, model=model)
        except Exception as e:
            print(f'[warn] Gemini API failed ({e}); using offline fallback', flush=True)
    return fallback_parse(utterance, obj_names, obj_labels, shelf_names, free_idx)


def send_udp_priors(udp_addr, po, ps):
    host, port = udp_addr.rsplit(':', 1)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    msg_o = 'prior,obj,' + ','.join(f'{v:.4f}' for v in po)
    msg_s = 'prior,shelf,' + ','.join(f'{v:.4f}' for v in ps)
    sock.sendto(msg_o.encode('ascii'), (host, int(port)))
    sock.sendto(msg_s.encode('ascii'), (host, int(port)))
    sock.close()
    return msg_o, msg_s


def run_self_test():
    obj, shelves = SC.load('3obj')
    onames, snames = SC.names(obj, shelves)
    free = SC.free_shelves(obj, shelves)
    labels = ['水瓶', '馬克杯', '可樂罐']
    tests = [
        ('幫我把左邊的水瓶放到上層左邊架子', 0, 4),
        ('拿中間的可樂罐放到下層右邊架子', 2, 3),
        ('pick the right mug and put on lower right shelf', 1, 3),
    ]
    for utt, exp_o, exp_s in tests:
        po, ps, reason, src = fallback_parse(utt, onames, labels, snames, free)
        got_o, got_s = int(np.argmax(po)), int(np.argmax(ps))
        print(f'[self-test] "{utt}" -> obj={got_o} (p={po[got_o]:.2f}), shelf={got_s} (p={ps[got_s]:.2f}) [{src}]')
        assert got_o == exp_o, f'expected obj {exp_o}, got {got_o} ({po})'
        assert got_s == exp_s, f'expected shelf {exp_s}, got {got_s} ({ps})'
        assert abs(po.sum() - 1.0) < 1e-6 and abs(ps.sum() - 1.0) < 1e-6
    # Verify wire format matches assist_ros.py parser
    m_o = 'prior,obj,' + ','.join(f'{v:.4f}' for v in po)
    assert m_o.startswith('prior,obj,') and len(m_o.split(',')) == 2 + len(obj)

    # Crowded 6-bottle laboratory scene tests (peaked + ambiguous twin-bottle split)
    obj_c, sh_c = SC.load('crowded')
    on_c, sn_c = SC.names(obj_c, sh_c)
    free_c = SC.free_shelves(obj_c, sh_c)
    lab_labels = ['水瓶', '水瓶', '試劑瓶', '試劑瓶', '燒杯', '燒杯']
    po_amb, ps_amb, _, src = fallback_parse('幫我拿試劑瓶放到上層架子', on_c, lab_labels, sn_c, free_c)
    top2 = sorted(np.argsort(po_amb)[-2:].tolist())
    assert top2 == [2, 3] and abs(po_amb[2] - po_amb[3]) < 1e-6 and po_amb[2] > 0.35, f'ambiguous split failed: {po_amb}'
    print(f'[self-test] crowded ambiguous "試劑瓶" -> top2={top2} (p={po_amb[2]:.2f}, {po_amb[3]:.2f}) [{src}]')

    po_sp, ps_sp, _, _ = fallback_parse('把下層左架子左邊的燒杯放到上層右架子', on_c, lab_labels, sn_c, free_c)
    assert int(np.argmax(po_sp)) == 5 and int(np.argmax(ps_sp)) == 3, f'crowded specific failed: {po_sp}, {ps_sp}'
    print(f'[self-test] crowded specific "左邊燒杯->上層右架" -> obj={int(np.argmax(po_sp))} (p={po_sp.max():.2f}), shelf={int(np.argmax(ps_sp))} (p={ps_sp.max():.2f})')
    print('[self-test] ALL GEMINI PRIOR NODE CHECKS PASSED!')


def main():
    ap = argparse.ArgumentParser(description='Gemini API semantic goal prior node for assist_ros.py')
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--scene', default='3obj', help='3obj | crowded | crowded12 | layout.json')
    ap.add_argument('--obj-labels', default='', help='Comma-separated semantic labels (e.g. 水瓶,馬克杯,可樂罐)')
    ap.add_argument('--model', default='gemini-2.5-flash', help='Gemini model name')
    ap.add_argument('--udp', default='127.0.0.1:50555', help='Target UDP host:port (udp_tcp_relay.py); empty=print only')
    ap.add_argument('--text', default='', help='Single utterance mode (if empty, enters interactive prompt)')
    a = ap.parse_args()
    if a.self_test:
        run_self_test()
        return

    obj, shelves = SC.load(a.scene)
    onames, snames = SC.names(obj, shelves)
    free = SC.free_shelves(obj, shelves)
    labels = [s.strip() for s in a.obj_labels.split(',') if s.strip()]

    def handle(utt):
        po, ps, reason, src = parse_utterance(utt, onames, labels, snames, free, model=a.model)
        print(f'[{src}] reason: {reason}')
        print(f'  obj_prior   = {np.round(po, 3).tolist()} (top: obj {int(np.argmax(po))} / {onames[int(np.argmax(po))]})')
        print(f'  shelf_prior = {np.round(ps, 3).tolist()} (top: shelf {int(np.argmax(ps))} / {snames[int(np.argmax(ps))]})')
        if a.udp:
            mo, ms = send_udp_priors(a.udp, po, ps)
            print(f'  sent UDP -> {a.udp}: {mo} | {ms}')

    if a.text:
        handle(a.text)
    else:
        print(f'Gemini Semantic Prior Node ready (scene={a.scene}, model={a.model}, key={"SET" if os.environ.get("GEMINI_API_KEY") else "UNSET -> offline fallback"})')
        print('輸入中文或英文指令（例如：幫我拿左邊的水瓶放到上層架子），按 Ctrl-C 結束：')
        while True:
            try:
                utt = input('> ').strip()
            except (EOFError, KeyboardInterrupt):
                break
            if utt:
                handle(utt)


if __name__ == '__main__':
    main()
