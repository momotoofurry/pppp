#!/usr/bin/env python3
"""Gate-3 / R22 Statistical & Safety Evaluation Suite (PREREG_GATE3_DRAFT v0.3).

Provides:
1. Primary T1 paired efficacy test (Shapiro-Wilk -> paired t / Wilcoxon + bootstrap 95% CI).
2. Linear Mixed-Effects sensitivity analysis: accuracy ~ condition + (1 | subject_id)
   (uses statsmodels.formula.api.mixedlm when installed; exact balanced-LMM fallback otherwise).
3. Standalone safety report: pooled Pure Tabletop Rest FA/min, FA/1000s (exact Poisson 95% CI),
   stop-after-false-activation latency (median / P95 / max ms), and ConfStateMachine rejection rate.
4. Cold-start window breakdown (before first confirmed grasp / during Static fallback).
5. Infrastructure-yield dose-response correlation (confirmed windows vs Post-Probe Active-BA gain).

Usage:
  python3 src/r21_gate3_stats.py --selftest
  python3 src/r21_gate3_stats.py --input cohort_gate3.json [--out report.json]
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy import stats


def poisson_rate_ci(events: int, exposure_min: float, alpha: float = 0.05) -> Tuple[float, float, float]:
    """Exact Garwood/chi-square 95% CI for Poisson rate (events / exposure_min)."""
    if exposure_min <= 0.0:
        return (0.0, 0.0, float("inf"))
    rate = events / exposure_min
    lo = 0.0 if events == 0 else 0.5 * stats.chi2.ppf(alpha / 2.0, 2 * events) / exposure_min
    hi = 0.5 * stats.chi2.ppf(1.0 - alpha / 2.0, 2 * (events + 1)) / exposure_min
    return (float(rate), float(lo), float(hi))


def bootstrap_mean_ci(
    diffs: np.ndarray, n_boot: int = 10000, alpha: float = 0.05, seed: int = 20261216
) -> Tuple[float, float]:
    rng = np.random.default_rng(seed)
    n = len(diffs)
    if n == 0:
        return (0.0, 0.0)
    idx = rng.integers(0, n, size=(n_boot, n))
    means = diffs[idx].mean(axis=1)
    lo, hi = np.quantile(means, [alpha / 2.0, 1.0 - alpha / 2.0])
    return (float(lo), float(hi))


def fit_mixed_effects(
    subject_ids: List[str], static_ba: np.ndarray, coupled_ba: np.ndarray
) -> Dict[str, Any]:
    """Fit accuracy ~ condition + (1 | subject_id); uses t(n-1) reference and falls back on boundary/warning."""
    import warnings
    n = len(subject_ids)
    try:
        import pandas as pd
        import statsmodels.formula.api as smf

        rows = []
        for sid, s_val, c_val in zip(subject_ids, static_ba, coupled_ba):
            rows.append({"subject_id": sid, "condition": 0, "accuracy": float(s_val)})
            rows.append({"subject_id": sid, "condition": 1, "accuracy": float(c_val)})
        df = pd.DataFrame(rows)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            md = smf.mixedlm("accuracy ~ condition", df, groups=df["subject_id"])
            mdf = md.fit(reml=True)
        re_var = float(mdf.cov_re.iloc[0, 0])
        has_warn = any("converg" in str(w.message).lower() or "boundary" in str(w.message).lower() for w in caught)
        if (not mdf.converged) or has_warn or re_var <= 1e-8:
            raise RuntimeError("Boundary/non-convergent mixedlm fit -> exact balanced LMM fallback")
        beta = float(mdf.fe_params["condition"])
        se = float(mdf.bse_fe["condition"])
        t_val = beta / se if se > 1e-12 else 0.0
        # Use finite-sample t(n-1) reference rather than anti-conservative normal z at n=12
        p_two = float(2.0 * stats.t.sf(abs(t_val), df=max(1, n - 1)))
        resid_var = float(mdf.scale)
        icc = re_var / max(1e-12, re_var + resid_var)
        return {
            "backend": "statsmodels.mixedlm_tref",
            "converged": True,
            "beta_pp": round(beta, 4),
            "se_pp": round(se, 4),
            "t_stat": round(t_val, 4),
            "df": max(1, n - 1),
            "p_two_sided": round(p_two, 6),
            "p_one_sided": round(p_two / 2.0 if beta >= 0 else 1.0 - p_two / 2.0, 6),
            "random_intercept_var": round(re_var, 4),
            "residual_var": round(resid_var, 4),
            "icc": round(icc, 4),
        }
    except Exception:
        # Exact closed-form REML for balanced 2-condition random-intercept model
        diffs = coupled_ba - static_ba
        subj_means = 0.5 * (coupled_ba + static_ba)
        beta = float(np.mean(diffs))
        sd_diff = float(np.std(diffs, ddof=1)) if n > 1 else 0.0
        se = sd_diff / math.sqrt(n) if n > 0 else 0.0
        t_val = beta / se if se > 1e-12 else 0.0
        p_two = float(2.0 * stats.t.sf(abs(t_val), df=max(1, n - 1)))
        resid_var = 0.5 * (sd_diff ** 2)
        between_var = float(np.var(subj_means, ddof=1)) if n > 1 else 0.0
        re_var = max(0.0, between_var - 0.5 * resid_var)
        icc = re_var / max(1e-12, re_var + resid_var)
        return {
            "backend": "closed_form_balanced_lmm",
            "converged": True,
            "beta_pp": round(beta, 4),
            "se_pp": round(se, 4),
            "t_stat": round(t_val, 4),
            "p_two_sided": round(p_two, 6),
            "p_one_sided": round(p_two / 2.0 if beta >= 0 else 1.0 - p_two / 2.0, 6),
            "random_intercept_var": round(re_var, 4),
            "residual_var": round(resid_var, 4),
            "icc": round(icc, 4),
        }


def evaluate_cohort(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Run full PREREG_GATE3_DRAFT v0.3 evaluation on per-subject records."""
    if not records:
        raise ValueError("Empty cohort records")

    sids = [str(r["subject_id"]) for r in records]
    static_ba = np.array([float(r["static_ba_pp"]) for r in records], dtype=float)
    coupled_ba = np.array([float(r["coupled_ba_pp"]) for r in records], dtype=float)
    diffs = coupled_ba - static_ba
    n = len(records)

    # 1. Primary T1 paired efficacy test (fixed primary one-sided paired t; Wilcoxon reported as non-parametric sensitivity without two-stage peeking)
    t_res = stats.ttest_rel(coupled_ba, static_ba, alternative="greater")
    t_stat, p_one = float(t_res.statistic), float(t_res.pvalue)
    w_res = stats.wilcoxon(coupled_ba, static_ba, alternative="greater") if np.any(diffs != 0) else None
    w_p_one = float(w_res.pvalue) if w_res is not None else 1.0
    shapiro_p = float(stats.shapiro(diffs).pvalue) if n >= 3 else 1.0

    mean_gain = float(np.mean(diffs))
    ci_lo, ci_hi = bootstrap_mean_ci(diffs, alpha=0.05)
    lb_95_one_sided, _ = bootstrap_mean_ci(diffs, alpha=0.10)
    efficacy_pass = (mean_gain >= 2.0) and (p_one < 0.05)

    # 2. Mixed-Effects sensitivity analysis
    lmm = fit_mixed_effects(sids, static_ba, coupled_ba)

    # 3. Co-primary pooled Pure Tabletop Rest safety gate + standalone safety metrics
    rest_min = np.array([float(r.get("pure_rest_min", 5.0)) for r in records], dtype=float)
    fa_static_cnt = np.array([int(r.get("fa_static_count", 0)) for r in records], dtype=int)
    fa_coupled_cnt = np.array([int(r.get("fa_coupled_count", 0)) for r in records], dtype=int)

    fa_static_rate = fa_static_cnt / np.maximum(1e-9, rest_min)
    fa_coupled_rate = fa_coupled_cnt / np.maximum(1e-9, rest_min)
    mean_fa_static = float(np.mean(fa_static_rate))
    mean_fa_coupled = float(np.mean(fa_coupled_rate))
    mean_fa_diff = float(np.mean(fa_coupled_rate - fa_static_rate))
    safety_pass = (mean_fa_diff <= 0.50) and (mean_fa_coupled <= max(2.00, mean_fa_static))

    total_rest_min = float(np.sum(rest_min))
    p_rate_c, p_lo_c, p_hi_c = poisson_rate_ci(int(np.sum(fa_coupled_cnt)), total_rest_min)
    p_rate_s, p_lo_s, p_hi_s = poisson_rate_ci(int(np.sum(fa_static_cnt)), total_rest_min)

    # Stop-after-false-activation latency (ms)
    stop_lat_ms: List[float] = []
    for r in records:
        stop_lat_ms.extend([float(x) for x in r.get("stop_after_fa_ms", [])])
    if stop_lat_ms:
        arr_lat = np.array(stop_lat_ms, dtype=float)
        stop_lat_summary = {
            "n_events": len(stop_lat_ms),
            "median_ms": round(float(np.median(arr_lat)), 2),
            "p95_ms": round(float(np.percentile(arr_lat, 95)), 2),
            "max_ms": round(float(np.max(arr_lat)), 2),
        }
    else:
        stop_lat_summary = {"n_events": 0, "median_ms": None, "p95_ms": None, "max_ms": None}

    # ConfStateMachine rejection rate
    tot_conf = sum(int(r.get("confirmed_segments", 0)) for r in records)
    tot_rej = sum(int(r.get("rejected_segments", 0)) for r in records)
    rej_rate = tot_rej / max(1, tot_conf + tot_rej)

    # 4. Cold-start window breakdown (before first confirmed grasp / Static fallback)
    cs_ba = [float(r["cold_start_ba_pp"]) for r in records if "cold_start_ba_pp" in r]
    cs_fa = [float(r["cold_start_fa_per_min"]) for r in records if "cold_start_fa_per_min" in r]
    fb_pct = [float(r["static_fallback_pct"]) for r in records if "static_fallback_pct" in r]
    cold_start_summary = {
        "n_reported": len(cs_ba),
        "cold_start_ba_mean_pp": round(float(np.mean(cs_ba)), 2) if cs_ba else None,
        "cold_start_fa_per_min_mean": round(float(np.mean(cs_fa)), 3) if cs_fa else None,
        "static_fallback_pct_mean": round(float(np.mean(fb_pct)), 2) if fb_pct else None,
    }

    # 5. Within-subject offline subsampling dose-response (25% / 50% / 75% / 100%) + yield counts
    yields = np.array([int(r.get("confirmed_windows_total", 0)) for r in records], dtype=float)
    frac_keys = ("25", "50", "75", "100")
    ws_curves: Dict[str, List[float]] = {k: [] for k in frac_keys}
    for r in records:
        dr = r.get("dose_response_ba_pp")
        if isinstance(dr, dict) and all(k in dr for k in frac_keys):
            for k in frac_keys:
                ws_curves[k].append(float(dr[k]))
    if ws_curves["100"]:
        arr25 = np.array(ws_curves["25"], dtype=float)
        arr100 = np.array(ws_curves["100"], dtype=float)
        d_100_25 = arr100 - arr25
        t_dr = stats.ttest_rel(arr100, arr25, alternative="greater") if len(d_100_25) >= 2 else None
        dose_response = {
            "type": "within_subject_subsampling_replay",
            "n_subjects_with_curve": len(arr100),
            "mean_confirmed_windows": round(float(np.mean(yields)), 1),
            "min_confirmed_windows": int(np.min(yields)),
            "max_confirmed_windows": int(np.max(yields)),
            "mean_ba_by_pct_pp": {k: round(float(np.mean(ws_curves[k])), 2) for k in frac_keys},
            "gain_100_vs_25_pp": round(float(np.mean(d_100_25)), 2),
            "p_100_gt_25_one_sided": round(float(t_dr.pvalue), 6) if t_dr is not None else None,
        }
    else:
        dose_response = {
            "type": "yield_counts_only",
            "mean_confirmed_windows": round(float(np.mean(yields)), 1),
            "min_confirmed_windows": int(np.min(yields)),
            "max_confirmed_windows": int(np.max(yields)),
        }

    # 6. Practical comparator: Coupled vs Static + ~1 min Pre-Probe Supervised Recalibration
    recal_pairs = [
        (float(r["coupled_ba_pp"]), float(r["recalib_1min_ba_pp"]))
        for r in records if "recalib_1min_ba_pp" in r
    ]
    if recal_pairs:
        c_arr = np.array([p[0] for p in recal_pairs], dtype=float)
        rc_arr = np.array([p[1] for p in recal_pairs], dtype=float)
        rc_diff = c_arr - rc_arr
        rc_lo, rc_hi = bootstrap_mean_ci(rc_diff, alpha=0.05)
        recalib_1min_cmp = {
            "n_subjects": len(recal_pairs),
            "recalib_1min_mean_pp": round(float(np.mean(rc_arr)), 2),
            "coupled_minus_recalib_1min_pp": round(float(np.mean(rc_diff)), 2),
            "bootstrap_95ci_pp": [round(rc_lo, 2), round(rc_hi, 2)],
        }
    else:
        recalib_1min_cmp = {"n_subjects": 0}

    return {
        "n_subjects": n,
        "t1_primary": {
            "static_mean_pp": round(float(np.mean(static_ba)), 2),
            "coupled_mean_pp": round(float(np.mean(coupled_ba)), 2),
            "mean_gain_pp": round(mean_gain, 2),
            "sd_gain_pp": round(float(np.std(diffs, ddof=1)) if n > 1 else 0.0, 2),
            "bootstrap_95_one_sided_lb_pp": round(lb_95_one_sided, 2),
            "bootstrap_95ci_descriptive_pp": [round(ci_lo, 2), round(ci_hi, 2)],
            "shapiro_p_diagnostic": round(shapiro_p, 6),
            "primary_test": "one_sided_paired_t",
            "t_stat": round(t_stat, 4),
            "p_one_sided": round(p_one, 6),
            "wilcoxon_sensitivity_p_one_sided": round(w_p_one, 6),
            "efficacy_pass": bool(efficacy_pass),
        },
        "mixed_effects_sensitivity": lmm,
        "safety_report": {
            "total_pure_rest_min": round(total_rest_min, 2),
            "mean_fa_static_per_min": round(mean_fa_static, 3),
            "mean_fa_coupled_per_min": round(mean_fa_coupled, 3),
            "mean_fa_diff_per_min": round(mean_fa_diff, 3),
            "pooled_static_fa_per_1000s": [round(x * 1000.0 / 60.0, 2) for x in (p_rate_s, p_lo_s, p_hi_s)],
            "pooled_coupled_fa_per_1000s": [round(x * 1000.0 / 60.0, 2) for x in (p_rate_c, p_lo_c, p_hi_c)],
            "safety_gate_pass": bool(safety_pass),
            "stop_after_fa_latency": stop_lat_summary,
            "conf_sm_confirmed_segments": tot_conf,
            "conf_sm_rejected_segments": tot_rej,
            "conf_sm_rejection_rate": round(rej_rate, 4),
        },
        "cold_start": cold_start_summary,
        "within_subject_dose_response": dose_response,
        "recalib_1min_comparator": recalib_1min_cmp,
        "t1_overall_pass": bool(efficacy_pass and safety_pass),
    }


def run_selftest() -> None:
    """Verify all metrics & statistical pipelines on synthetic n=12 Gate-3 cohort."""
    rng = np.random.default_rng(42)
    records = []
    for i in range(12):
        base = float(rng.normal(71.0, 6.0))
        confirmed_w = int(rng.integers(140, 290))
        # Realistic slight dose-response + subject noise
        gain = 2.0 + 0.015 * (confirmed_w - 140) + float(rng.normal(0.0, 1.8))
        records.append({
            "subject_id": f"S{i+1:02d}",
            "static_ba_pp": round(base, 2),
            "coupled_ba_pp": round(base + gain, 2),
            "pure_rest_min": 5.0,
            "fa_static_count": int(rng.integers(0, 3)),
            "fa_coupled_count": int(rng.integers(0, 3)),
            "stop_after_fa_ms": [float(rng.normal(210.0, 25.0)) for _ in range(int(rng.integers(1, 4)))],
            "confirmed_segments": int(rng.integers(28, 48)),
            "rejected_segments": int(rng.integers(6, 18)),
            "confirmed_windows_total": confirmed_w,
            "recalib_1min_ba_pp": round(base + gain - 0.3 + float(rng.normal(0.0, 0.8)), 2),
            "dose_response_ba_pp": {
                "25": round(base + 0.30 * gain, 2),
                "50": round(base + 0.62 * gain, 2),
                "75": round(base + 0.86 * gain, 2),
                "100": round(base + gain, 2),
            },
            "cold_start_ba_pp": round(base - 1.2, 2),
            "cold_start_fa_per_min": round(float(rng.uniform(0.0, 0.8)), 2),
            "static_fallback_pct": round(float(rng.uniform(3.0, 12.0)), 2),
        })
    res = evaluate_cohort(records)
    assert res["n_subjects"] == 12
    assert res["t1_overall_pass"] is True
    assert res["mixed_effects_sensitivity"]["converged"] is True
    assert res["safety_report"]["stop_after_fa_latency"]["median_ms"] is not None
    assert 0.0 < res["safety_report"]["conf_sm_rejection_rate"] < 1.0
    assert res["within_subject_dose_response"]["gain_100_vs_25_pp"] > 0.0
    assert res["recalib_1min_comparator"]["n_subjects"] == 12
    # Explicit k=0 Garwood CI check (must not return NaN)
    r0, lo0, hi0 = poisson_rate_ci(0, 60.0)
    assert r0 == 0.0 and lo0 == 0.0 and math.isfinite(hi0) and hi0 > 0.0
    print("[PASS] r21_gate3_stats selftest (incl. k=0 Garwood CI):", json.dumps(res, indent=2))


def main() -> None:
    ap = argparse.ArgumentParser(description="Gate-3 / R22 statistics & safety report")
    ap.add_argument("--selftest", action="store_true", help="Run synthetic n=12 self-test")
    ap.add_argument("--input", type=Path, help="Path to cohort JSON list of per-subject dicts")
    ap.add_argument("--out", type=Path, help="Optional output JSON report path")
    args = ap.parse_args()

    if args.selftest:
        run_selftest()
        return
    if not args.input:
        ap.error("Provide --selftest or --input <cohort.json>")
    records = json.loads(args.input.read_text(encoding="utf-8"))
    res = evaluate_cohort(records)
    out_str = json.dumps(res, indent=2)
    if args.out:
        args.out.write_text(out_str + "\n", encoding="utf-8")
        print(f"Wrote {args.out}")
    else:
        print(out_str)


if __name__ == "__main__":
    main()
