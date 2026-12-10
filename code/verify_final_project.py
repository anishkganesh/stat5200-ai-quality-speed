"""Independently verify the original quality-and-speed project from pinned raw data.

This script does not import or run build_data.py or the R analysis. It reconstructs
the participant sample and evaluator means, fits binary-outcome regressions by
NumPy least squares, and checks HC1 against its two-group closed form. Student-t
probabilities use an incomplete-beta implementation, without a SciPy dependency.
Only aggregate statistics and source hashes are written; no participant IDs.

Run from any directory: python code/verify_final_project.py
The optional --compare flag also checks the R output tables after independent
calculations have finished. The default output is results/final_project_verification.json.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import re

import numpy as np
import pandas as pd


FIELDS = ["treatment", "a_first", "occupation", "incentive_arm",
          "time1", "time2", "overall1", "overall2"]


def beta_fraction(a: float, b: float, x: float) -> float:
    """Continued fraction for the regularized incomplete beta function."""
    floor = 1e-300
    qab, qap, qam = a + b, a + 1, a - 1
    c = 1.0
    d = 1 - qab * x / qap
    d = 1 / (d if abs(d) > floor else floor)
    result = d
    for m in range(1, 10001):
        m2 = 2 * m
        for term in (m * (b - m) * x / ((qam + m2) * (a + m2)),
                     -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))):
            d = 1 + term * d
            c = 1 + term / c
            d = d if abs(d) > floor else floor
            c = c if abs(c) > floor else floor
            d = 1 / d
            change = d * c
            result *= change
        if abs(change - 1) < 2e-14:
            return result
    raise ArithmeticError("Incomplete-beta fraction did not converge")


def regularized_beta(x: float, a: float, b: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    leading = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                       + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1) / (a + b + 2):
        return leading * beta_fraction(a, b, x) / a
    return 1 - leading * beta_fraction(b, a, 1 - x) / b


def t_two_sided_p(t: float, df: int) -> float:
    return regularized_beta(df / (df + t * t), df / 2, 0.5)


def t_critical(df: int) -> float:
    lo, hi = 0.0, 32.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if t_two_sided_p(mid, df) > 0.05:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def csv_lower(path: Path, fields: list[str]) -> pd.DataFrame:
    frame = pd.read_csv(path, encoding="latin1", low_memory=False,
                        usecols=lambda name: name.lower() in fields)
    frame.columns = frame.columns.str.lower()
    return frame


def rebuild_raw(repo: Path) -> tuple[pd.DataFrame, dict]:
    raw, source = repo / "data/raw", repo / "sources/code"
    manifest = json.loads((repo / "sources/manifest.json").read_text(encoding="utf-8"))
    hashes = {}
    for item in manifest["files"]:
        path = (repo / item["path"]).resolve()
        if not path.is_relative_to(repo):
            raise ValueError("Manifest path leaves repository")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != item["sha256"]:
            raise AssertionError("Source hash mismatch: " + item["path"])
        hashes[item["path"]] = digest

    columns = ["prolific_pid", "startdate", "finished", "consent", "consent_exact",
               "treatment", "a_first", "occupation", "incentive_arm"]
    columns += [f"time{i}_{j}" for i in (1, 2) for j in (4, 5, 6, 7)]
    survey = csv_lower(raw / "fullsurvey.csv", columns)
    flow = {"raw_rows": len(survey)}
    survey = survey.loc[survey.finished.ne(0)].copy()
    flow["finished"] = len(survey)
    survey = survey.loc[~(survey.consent.eq(2) | survey.consent_exact.eq(2))].copy()
    flow["consent"] = len(survey)
    survey["task_day"] = pd.to_datetime(survey.startdate.str[:10], format="%Y-%m-%d")
    earliest_task = survey.groupby("prolific_pid").task_day.min()
    survey = survey.sort_values("startdate", kind="stable").groupby(
        "prolific_pid", sort=True, as_index=False).head(1).copy()
    flow["unique_earliest_response"] = len(survey)

    stata_clean = (source / "2 - clean.do").read_text(encoding="utf-8")
    exclusions = [line for line in stata_clean.splitlines()
                  if line.startswith(("gen plagiarism", "gen empty", "gen gradedfirst",
                                      "replace multiplesurveys"))]
    flags = set(re.findall(r'prolific_pid=="([0-9a-f]+)"', "\n".join(exclusions)))
    assert len(flags) == 6
    survey = survey.loc[~survey.prolific_pid.isin(flags)].copy()
    flow["manual_flags"] = len(survey)

    quality_parts = []
    for name in ("grading.xlsx", "grading_retry.xlsx"):
        q = pd.read_excel(raw / name, usecols=["prolific_pid", "qcheck"])
        q["qcheck"] = q.qcheck.replace({3: 1})
        q = q.loc[~q.prolific_pid.isin(["", "1", "2", "3", "4"])]
        quality_parts.append(q.groupby("prolific_pid").qcheck.agg(["min", "max"]))
    q = pd.concat(quality_parts)
    assert q.groupby(level=0).nunique().le(1).all().all()
    q = q.groupby(level=0).agg({"min": "min", "max": "max"})
    bad_quality = q.index[q["min"].lt(1) | q["max"].gt(1)]
    survey = survey.loc[~survey.prolific_pid.isin(bad_quality)].copy()
    flow["submission_quality"] = len(survey)

    grades = csv_lower(raw / "grading_long_complete.csv",
                       ["prolific_pid", "grader_id", "startdate", "essaynum", "overall", "retry"])
    grades["grade_day"] = pd.to_datetime(grades.startdate.str[:10], format="%Y-%m-%d")
    earliest_grade = grades.groupby("grader_id").grade_day.min()
    graded_before = survey.task_day.gt(survey.prolific_pid.map(earliest_grade))
    survey = survey.loc[~graded_before].copy()
    flow["graded_before_writing"] = len(survey)
    assert list(flow.values()) == [786, 539, 523, 505, 499, 457, 453]
    assert survey.prolific_pid.is_unique

    grade_flow = {"raw_grade_rows": len(grades)}
    stata_grades = (source / "3 - grade cleaning_jul21.do").read_text(encoding="utf-8")
    test_line = next(line for line in stata_grades.splitlines()
                     if line.startswith("drop if grader_id=="))
    test_id = re.search(r'grader_id=="([0-9a-f]+)"', test_line).group(1)
    grades = grades.loc[grades.grader_id.ne(test_id)].copy()
    grade_flow["author_test_removed"] = len(grades)
    grades = grades.loc[grades.retry.ne(1)].copy()
    grade_flow["retries_removed"] = len(grades)
    prior_task = grades.grader_id.map(earliest_task)
    grades = grades.loc[~grades.grade_day.gt(prior_task)].copy()
    grade_flow["previous_participants_removed"] = len(grades)
    grades = grades.loc[grades.overall.notna()].copy()
    grade_flow["missing_grades_removed"] = len(grades)

    # Independently construct per-evaluator paired observations, then solve OLS.
    # Preserve source handling of repeated evaluator rows, including same-ID pairs.
    validation = grades.loc[grades.prolific_pid.str.lower().ne("chatgpt")]
    assert validation.grader_id.str[:15].nunique() == validation.grader_id.nunique()
    grader_pairs = defaultdict(list)
    for _, essay in validation.groupby(["prolific_pid", "essaynum"], sort=True):
        ordered = essay.sort_values("grader_id", kind="stable")
        records = list(ordered[["grader_id", "overall"]].itertuples(index=False, name=None))
        for i, (first, score_i) in enumerate(records):
            for second, score_j in records[i + 1:]:
                if first == second:
                    grader_pairs[first].append((score_i, score_i))
                else:
                    grader_pairs[first].append((score_j, score_i))
                    grader_pairs[second].append((score_i, score_j))
    slopes = {}
    for grader, pairs in grader_pairs.items():
        values = np.array(pairs, dtype=float)
        design = np.column_stack([np.ones(len(values)), values[:, 0]])
        assert np.linalg.matrix_rank(design) == 2
        slopes[grader] = np.linalg.lstsq(design, values[:, 1], rcond=None)[0][1]
    rejected = {g for g, slope in slopes.items() if slope < 0.1}
    assert len(rejected) == 23
    grades = grades.loc[~grades.grader_id.isin(rejected)].copy()
    grade_flow["low_reliability_removed"] = len(grades)
    means = grades.pivot_table(index="prolific_pid", columns="essaynum", values="overall",
                               aggfunc="mean")
    for task in (1, 2):
        components = survey[[f"time{task}_{j}" for j in (4, 5, 6, 7)]].to_numpy(float)
        survey[f"time{task}"] = np.sum(components, axis=1)
        essay = np.where(survey.a_first.eq(1), "A" if task == 1 else "B",
                         "B" if task == 1 else "A")
        survey[f"overall{task}"] = [means.at[pid, e] if pid in means.index else np.nan
                                    for pid, e in zip(survey.prolific_pid, essay)]
    prepared = survey.sort_values("prolific_pid", kind="stable")[FIELDS].reset_index(drop=True)
    expected = pd.read_csv(repo / "data/derived/participants.csv")
    assert list(expected.columns) == FIELDS and expected.shape == prepared.shape
    discrepancies = {}
    for col in FIELDS:
        if col in ("occupation", "incentive_arm"):
            assert prepared[col].eq(expected[col]).all(), col
        else:
            a, b = prepared[col].to_numpy(), expected[col].to_numpy()
            assert np.array_equal(np.isnan(a), np.isnan(b)), col
            error = float(np.nanmax(np.abs(a - b)))
            assert np.allclose(a, b, atol=1e-12, rtol=0, equal_nan=True), (col, error)
            discrepancies[col] = error
    audit = {"source_sha256": hashes, "sample_flow": flow, "grade_flow": grade_flow,
             "rejected_graders": len(rejected),
             "reliability_slope_min_distance_from_cutoff": float(min(abs(s - .1) for s in slopes.values())),
             "prepared_numeric_max_absolute_errors": discrepancies,
             "prepared_categorical_and_missingness_match": True}
    audit["project_input_sha256"] = {
        str(path): hashlib.sha256((repo / path).read_bytes()).hexdigest()
        for path in (Path("data/derived/participants.csv"), Path("proposal.tex"), Path("data/codebook.md"))}
    return prepared, audit


def fit_binary(group: pd.Series, y: pd.Series) -> dict:
    treatment = np.asarray(group, dtype=float)
    response = np.asarray(y, dtype=float)
    design = np.column_stack([np.ones(len(treatment)), treatment])
    n, k = design.shape
    coefficient = np.linalg.lstsq(design, response, rcond=None)[0]
    error = response - design @ coefficient
    bread = np.linalg.inv(design.T @ design)
    score = design * error[:, None]
    covariance = n / (n - k) * bread @ (score.T @ score) @ bread
    se = float(np.sqrt(covariance[1, 1]))
    groups = {}
    for arm, name in ((0, "control"), (1, "treatment")):
        values = response[treatment == arm]
        groups[name] = {"n": len(values), "successes": int(values.sum()), "rate": float(values.mean())}
    c, t = groups["control"], groups["treatment"]
    closed_variance = n / (n - k) * (c["rate"] * (1 - c["rate"]) / c["n"]
                                    + t["rate"] * (1 - t["rate"]) / t["n"])
    assert abs(coefficient[1] - (t["rate"] - c["rate"])) < 1e-12
    assert abs(covariance[1, 1] - closed_variance) < 1e-12
    critical = t_critical(n - k)
    estimate = float(coefficient[1])
    return {"n": n, "df": n - k, "estimate": estimate, "se_hc1": se,
            "t_statistic": estimate / se,
            "p_two_sided": t_two_sided_p(estimate / se, n - k),
            "critical_t": critical,
            "ci_low": estimate - critical * se, "ci_high": estimate + critical * se,
            "groups": groups, "hc1_closed_form_error": float(abs(covariance[1, 1] - closed_variance))}


def bounds(main: pd.DataFrame, grade: float, minutes: float, use_logic: bool) -> dict:
    arms = {}
    complete = main[["time2", "overall2"]].notna().all(axis=1)
    successes = complete & main.overall2.ge(grade) & main.time2.le(minutes)
    fail_known = main.overall2.lt(grade) | main.time2.gt(minutes)
    for arm, name in ((0, "control"), (1, "treatment")):
        mask = main.treatment.eq(arm)
        assigned = int(mask.sum())
        success = int((mask & successes).sum())
        incomplete = int((mask & ~complete).sum())
        known_failures = int((mask & ~complete & fail_known).sum())
        unknown = incomplete - known_failures if use_logic else incomplete
        arms[name] = {"assigned_n": assigned, "observed_successes": success,
                      "incomplete_n": incomplete, "incomplete_logically_known_failures": known_failures,
                      "unknown_joint_outcomes": unknown,
                      "rate_lower": success / assigned, "rate_upper": (success + unknown) / assigned}
    return {"method": "logical_information" if use_logic else "all_incomplete_unrestricted",
            "grade_threshold": grade, "time_threshold": minutes, "groups": arms,
            "effect_lower": arms["treatment"]["rate_lower"] - arms["control"]["rate_upper"],
            "effect_upper": arms["treatment"]["rate_upper"] - arms["control"]["rate_lower"],
            "interpretation": "Sample worst-case missing-outcome bounds, not confidence intervals"}


def independent_results(repo: Path) -> dict:
    assert abs(t_critical(1) - 1 / math.tan(math.pi * .025)) < 1e-10
    assert abs(t_two_sided_p(1, 1) - 0.5) < 1e-12
    data, raw_audit = rebuild_raw(repo)
    assert set(data.incentive_arm) == {"linear", "convex", "exact"}
    main = data.loc[data.incentive_arm.isin(["linear", "convex"])].copy()
    complete = main.dropna(subset=["time2", "overall2"])
    assert len(main) == 359 and len(complete) == 352
    sensitivities = []
    for grade in (4.5, 5.0, 5.5):
        for minutes in (15.0, 20.0, 25.0):
            y = (complete.overall2.ge(grade) & complete.time2.le(minutes)).astype(int)
            fitted = fit_binary(complete.treatment, y)
            fitted.update({"grade_threshold": grade, "time_threshold": minutes})
            sensitivities.append(fitted)
    primary = next(row for row in sensitivities if row["grade_threshold"] == 5 and row["time_threshold"] == 20)
    nonzero = complete.loc[complete.time2.gt(0)]
    zero_check = fit_binary(nonzero.treatment, (nonzero.overall2.ge(5) & nonzero.time2.le(20)).astype(int))
    availability = []
    group_summary = []
    for arm, name in ((0, "control"), (1, "treatment")):
        a = main.loc[main.treatment.eq(arm)]
        observed = complete.loc[complete.treatment.eq(arm)]
        good, fast = observed.overall2.ge(5), observed.time2.le(20)
        group_summary.append({
            "treatment": arm, "assigned_n": len(a),
            "time_observed_n": int(a.time2.notna().sum()),
            "grade_observed_n": int(a.overall2.notna().sum()),
            "complete_n": len(observed), "missing_either_n": len(a) - len(observed),
            "quality_success_n": int(good.sum()), "time_success_n": int(fast.sum()),
            "joint_success_n": int((good & fast).sum()),
            "quality_only_n": int((good & ~fast).sum()), "time_only_n": int((~good & fast).sum()),
            "neither_n": int((~good & ~fast).sum()),
            "quality_rate": float(good.mean()), "time_rate": float(fast.mean()),
            "joint_rate": float((good & fast).mean())})
        availability.append({"group": name, "assigned": len(a),
                             "complete": int(a[["overall2", "time2"]].notna().all(axis=1).sum()),
                             "grade_missing": int(a.overall2.isna().sum()),
                             "time_missing": int(a.time2.isna().sum()),
                             "both_missing": int(a[["overall2", "time2"]].isna().all(axis=1).sum()),
                             "zero_time": int(a.time2.eq(0).sum())})
    return {"verification_status": "independent_calculations_complete",
            "methods": {"model": "unadjusted binary LPM: joint_success ~ 1 + assigned_treatment",
                        "variance": "HC1 n/(n-2), checked against binary two-group closed form",
                        "inference": "two-sided Student t, residual df n-2; 95% confidence interval",
                        "outcome": "post-task participant-mean retained-evaluator grade >= threshold AND self-reported minutes <= threshold",
                        "missingness": "primary requires both outcomes; bounds retain all 359 assigned main-sample participants",
                        "independence": "raw rebuild and all estimates calculated before any optional R-result comparison"},
            "raw_reconstruction": raw_audit, "availability": availability,
            "group_summary": group_summary,
            "primary": primary, "threshold_sensitivity": sensitivities,
            "missingness_bounds": [bounds(main, 5, 20, False), bounds(main, 5, 20, True)],
            "zero_time_exclusion": zero_check,
            "identification_caveats": [
                "Random assignment defines assignment effects; actual ChatGPT use is not the treatment regressor.",
                "The retained author sample is already conditional on consent, completion, and quality exclusions.",
                "The additional seven missing joint outcomes differ by assignment (one control, six treatment); complete-case selection may weaken a causal interpretation.",
                "Worst-case bounds address these seven outcomes only, not prior author exclusions or sampling uncertainty.",
                "Quality and time thresholds are course-project benchmarks, not validated professional acceptance standards.",
                "Nine threshold combinations are sensitivity analyses; their unadjusted intervals are not simultaneous inference.",
                "Self-reported time and participant-mean evaluator scores concern these experimental writing tasks, not other AI applications."]}


def compare_r(repo: Path, result: dict) -> dict:
    """Read R outputs only after completing every independent computation."""
    checks, hashes = [], {}

    def check(label: str, expected: float, actual: float, probability: bool = False) -> None:
        expected, actual = float(expected), float(actual)
        tolerance = (1e-25 + 1e-8 * abs(expected)) if probability else 1e-11
        error = abs(expected - actual)
        checks.append({"check": label, "expected": expected, "actual": actual,
                       "absolute_error": error, "passed": bool(math.isfinite(actual) and error <= tolerance)})

    def load(name: str) -> pd.DataFrame:
        path = repo / "results/tables" / name
        hashes[str(path.relative_to(repo))] = hashlib.sha256(path.read_bytes()).hexdigest()
        return pd.read_csv(path)

    def model_values(r: dict) -> dict:
        c, t = r["groups"]["control"], r["groups"]["treatment"]
        return {"grade_cutoff": 5, "time_cutoff": 20, "n": r["n"],
                "n_control": c["n"], "n_treatment": t["n"],
                "successes_control": c["successes"], "successes_treatment": t["successes"],
                "rate_control": c["rate"], "rate_treatment": t["rate"],
                "intercept": c["rate"], "effect": r["estimate"], "hc1_se": r["se_hc1"],
                "residual_df": r["df"], "ci95_lower": r["ci_low"], "ci95_upper": r["ci_high"],
                "p_value": r["p_two_sided"]}

    models = load("final_models.csv")
    assert len(models) == 2 and models.model.is_unique
    for label, independent in (("Primary complete outcomes", result["primary"]),
                               ("Exclude reported zero minutes", result["zero_time_exclusion"])):
        row = models.loc[models.model.eq(label)].iloc[0]
        for key, value in model_values(independent).items():
            check(label + ":" + key, value, row[key], probability=key == "p_value")

    sensitivity = load("final_threshold_sensitivity.csv")
    assert len(sensitivity) == 9 and not sensitivity.duplicated(["grade_cutoff", "time_cutoff"]).any()
    for independent in result["threshold_sensitivity"]:
        grade, minutes = independent["grade_threshold"], independent["time_threshold"]
        row = sensitivity.loc[sensitivity.grade_cutoff.eq(grade) & sensitivity.time_cutoff.eq(minutes)].iloc[0]
        expected = model_values(independent)
        expected.update({"grade_cutoff": grade, "time_cutoff": minutes})
        for key, value in expected.items():
            check(f"Sensitivity {grade},{minutes}:{key}", value, row[key], probability=key == "p_value")

    groups = load("final_group_summary.csv")
    assert len(groups) == 2 and groups.treatment.is_unique
    for independent in result["group_summary"]:
        row = groups.loc[groups.treatment.eq(independent["treatment"])].iloc[0]
        for key, value in independent.items():
            check(f"Group {independent['treatment']}:{key}", value, row[key])

    bound_table = load("final_missingness_bounds.csv")
    assert len(bound_table) == 2 and bound_table.approach.is_unique
    for label, independent in zip(("All incomplete outcomes unrestricted", "Use observed failing components"),
                                   result["missingness_bounds"]):
        row = bound_table.loc[bound_table.approach.eq(label)].iloc[0]
        c, t = independent["groups"]["control"], independent["groups"]["treatment"]
        expected = {"n": c["assigned_n"] + t["assigned_n"], "n_control": c["assigned_n"],
                    "n_treatment": t["assigned_n"], "missing_control": c["unknown_joint_outcomes"],
                    "missing_treatment": t["unknown_joint_outcomes"],
                    "lower_difference": independent["effect_lower"], "upper_difference": independent["effect_upper"]}
        for key, value in expected.items():
            check(label + ":" + key, value, row[key])

    # Verify all scalar macros used by the report as well as the unrounded tables.
    tex_path = repo / "final_report/results.tex"
    tex = tex_path.read_text(encoding="utf-8")
    hashes[str(tex_path.relative_to(repo))] = hashlib.sha256(tex_path.read_bytes()).hexdigest()
    macros = dict(re.findall(r"\\newcommand\{\\([A-Za-z]+)\}\{([^{}\n]+)\}", tex))
    p, z = result["primary"], result["zero_time_exclusion"]
    c, t = p["groups"]["control"], p["groups"]["treatment"]
    bound = result["missingness_bounds"][0]
    a0, a1 = bound["groups"]["control"], bound["groups"]["treatment"]
    integer_macros = {"FullN": 453, "MainN": 359, "CompleteN": p["n"],
        "ControlN": c["n"], "TreatmentN": t["n"], "ControlAssignedN": a0["assigned_n"],
        "TreatmentAssignedN": a1["assigned_n"], "ControlSuccessN": c["successes"],
        "TreatmentSuccessN": t["successes"], "MissingN": a0["incomplete_n"] + a1["incomplete_n"],
        "MissingControlN": a0["incomplete_n"], "MissingTreatmentN": a1["incomplete_n"], "ZeroExcludedN": z["n"]}
    one_decimal = {"ControlRate": 100 * c["rate"], "TreatmentRate": 100 * t["rate"],
        "EffectPP": 100 * p["estimate"], "SEPP": 100 * p["se_hc1"],
        "CILowerPP": 100 * p["ci_low"], "CIUpperPP": 100 * p["ci_high"],
        "MissingControlPct": 100 * a0["incomplete_n"] / a0["assigned_n"],
        "MissingTreatmentPct": 100 * a1["incomplete_n"] / a1["assigned_n"],
        "BoundsLowerPP": 100 * bound["effect_lower"], "BoundsUpperPP": 100 * bound["effect_upper"],
        "ZeroEffectPP": 100 * z["estimate"], "ZeroLowerPP": 100 * z["ci_low"], "ZeroUpperPP": 100 * z["ci_high"],
        "GridMinPP": 100 * min(r["estimate"] for r in result["threshold_sensitivity"]),
        "GridMaxPP": 100 * max(r["estimate"] for r in result["threshold_sensitivity"]),
        "GridMinCIPP": 100 * min(r["ci_low"] for r in result["threshold_sensitivity"])}
    for name, value in integer_macros.items():
        check("TeX macro:" + name, value, macros[name])
    for name, value in one_decimal.items():
        check("TeX macro:" + name, float(f"{value:.1f}"), macros[name])
    for name, value, digits in (("EffectDecimal", p["estimate"], 4),
                                ("InterceptDecimal", c["rate"], 4),
                                ("EffectRatio", t["rate"] / c["rate"], 2)):
        check("TeX macro:" + name, float(f"{value:.{digits}f}"), macros[name])
    return {"status": "pass" if all(item["passed"] for item in checks) else "fail",
            "numeric_comparisons": len(checks), "checks": checks,
            "maximum_absolute_error": max(item["absolute_error"] for item in checks),
            "compared_file_sha256": hashes}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path)
    parser.add_argument("--compare", action="store_true", help="Compare with generated R tables after independent computation")
    args = parser.parse_args()
    repo = args.repo.resolve()
    result = independent_results(repo)
    if args.compare:
        try:
            result["r_comparison"] = compare_r(repo, result)
            result["verification_status"] = result["r_comparison"]["status"]
        except (OSError, AssertionError, KeyError, IndexError, ValueError) as error:
            result["r_comparison"] = {"status": "fail", "error": type(error).__name__ + ": " + str(error)}
            result["verification_status"] = "fail"
    destination = args.output or repo / "results/final_project_verification.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    p = result["primary"]
    print(f"Independent verification: n={p['n']}; effect={p['estimate']:.12f}; HC1 SE={p['se_hc1']:.12f}")
    print(f"95% CI [{p['ci_low']:.12f}, {p['ci_high']:.12f}], p={p['p_two_sided']:.12g}")
    print("Aggregate verification saved to " + str(destination))
    if args.compare:
        print("R comparison: " + result["r_comparison"]["status"])
        if result["verification_status"] != "pass":
            raise SystemExit(1)


if __name__ == "__main__":
    main()
