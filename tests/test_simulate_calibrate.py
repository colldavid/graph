import os
import subprocess
import sys

import pytest

from deshgraph.calibrate import calibrate, config_with, features_for, labels_from, plan, predict, start_params, write_config
from deshgraph.config import load_config
from deshgraph.evaluate import evaluate
from deshgraph.score import score_pairs
from deshgraph.simulate import simulate


@pytest.fixture(scope="module")
def report(cfg):
    return evaluate(simulate(7), cfg)


def test_fast_predictor_matches_scoring_exactly(demo, cfg):
    edges = score_pairs(demo.links, cfg, demo.orgs)
    params = start_params(cfg)
    for pair, e in edges.items():
        links = [i.link for i in e.items]
        assert predict(features_for(links, cfg, demo.orgs), params, cfg) == pytest.approx(e.weight) or e.weight == 0


def test_simulation_is_deterministic_across_processes():
    code = (
        "from deshgraph.simulate import simulate; w = simulate(5); "
        "print(sorted(l.key for l in w.links), w.ratings, sorted(w.true_will.items()))"
    )
    outs = set()
    for hs in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": hs}
        outs.add(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True).stdout)
    assert len(outs) == 1


def test_identity_resolution_makes_no_wrong_merges(report):
    i = report.identity
    assert i["wrong"] == 0 and i["precision"] == 1.0
    assert i["baseline_wrong"] > 0  # merging on names alone does make mistakes (homonyms)
    assert i["recall"] > 0.75


def test_evidence_weights_beat_counting_records(report):
    assert report.ties["auc_engine"] > report.ties["auc_count"] + 0.05
    assert report.ties["auc_engine"] > 0.85


def test_engine_routes_beat_shortest_routes(report):
    r = report.routes
    assert r["pairs"] > 20
    assert r["engine_true"] > r["baseline_true"]


def test_calibration_moves_toward_the_truth(report):
    c = report.calibration
    assert c["recommended"]
    assert c["error_after"] < c["error_before"]
    assert c["brier_after"] < c["brier_before"]
    # and it reduces the engine's over-optimism about routes
    r = report.routes
    assert abs(r["calibrated_estimate"] - r["calibrated_true"]) < abs(r["engine_estimate"] - r["engine_true"])


def test_too_few_ratings_change_nothing(demo, cfg):
    labels = labels_from(demo, cfg)
    assert len(labels) < cfg.calibration.min_labels_per_param * 2
    cal = calibrate(labels[:3], cfg)
    assert cal.free == [] and not cal.recommended and cal.after == cal.before


def test_plan_spreads_requests_and_skips_rated_pairs(demo, cfg):
    reqs = plan(demo, cfg, n=12)
    rated = {(r.helper, r.asker) for r in demo.ratings}
    assert reqs and len(reqs) <= 12
    assert all(demo.people[r.rater].is_seed for r in reqs)
    assert not any((r.rater, r.contact) in rated for r in reqs)
    assert len({r.dominant for r in reqs}) >= 4  # several evidence types, not just LinkedIn


def test_written_config_loads_and_applies(tmp_path, cfg):
    w = simulate(7)
    from deshgraph.evaluate import dataset_from

    cal = calibrate(labels_from(dataset_from(w), cfg), cfg)
    path = write_config(cal, tmp_path / "proposed.yaml")
    proposed = load_config(path)
    assert proposed.evidence["mentored"].score == pytest.approx(round(cal.after["mentored"], 3))
    assert config_with(cfg, cal.after).half_life_years == pytest.approx(cal.after["half_life"])
    assert "PROPOSED" in path.read_text(encoding="utf-8")
