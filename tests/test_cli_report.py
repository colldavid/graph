"""The command line and reports, end to end on the demo data."""

import re
import shutil

import pytest

from deshgraph.cli import main

from .conftest import DEMO


def run(capsys, *argv):
    code = main(["--config", "tests/scoring_test.yaml", *argv])
    return code, capsys.readouterr().out


def test_milestone_1_done_check(capsys):
    """Handoff: `deshgraph path P001 P014` prints paths with evidence."""
    code, out = run(capsys, "path", "P001", "P014")
    assert code == 0
    assert "Dana Ortiz --> Lee Novak (target)" in out and "estimate 0.30" in out
    assert "mentoring, 2026 (DC-FIX-MENTOR-2026-01)" in out
    assert "co-inventors, patent US-FIX-0201, 2026" in out


def test_names_are_accepted_as_well_as_ids(capsys):
    _, out = run(capsys, "path", "Dana Ortiz", "Lee Novak")
    assert "estimate 0.30" in out


def test_validate_passes_on_demo(capsys):
    code, out = run(capsys, "validate")
    assert code == 0 and "No problems found" in out


def test_redaction_hides_every_name(capsys, tmp_path, demo):
    from deshgraph.cli import SHOWCASE_DATA
    from deshgraph.store import load_dataset

    show = load_dataset(SHOWCASE_DATA)  # the demo page uses the larger community
    names = [p.full_name for p in show.people.values()] + [o.name for o in show.orgs.values()]
    outputs = []
    for argv in (["path", "P009", "P015"], ["match"], ["plan", "--month", "2026-12"], ["connectors"], ["gaps"], ["why", "P004", "P016"]):
        outputs.append(run(capsys, "--redact", *argv)[1])
    main(["--config", "tests/scoring_test.yaml", "--redact", "demo", "--out", str(tmp_path / "demo"), "--no-validation", "--month", "2026-12"])
    capsys.readouterr()
    outputs.append((tmp_path / "demo" / "index.html").read_text(encoding="utf-8"))
    outputs += [p.read_text(encoding="utf-8") for p in (tmp_path / "demo" / "briefs").glob("*.html")]
    outputs.append((tmp_path / "demo" / "network.graphml").read_text(encoding="utf-8"))
    blob = "\n".join(outputs)
    leaked = [n for n in names if re.search(re.escape(n), blob)]
    assert leaked == []


def test_demo_builds_every_artifact(capsys, tmp_path):
    main(["--config", "tests/scoring_test.yaml", "demo", "--out", str(tmp_path / "d"), "--no-validation", "--month", "2026-12"])
    out = capsys.readouterr().out
    assert (tmp_path / "d" / "index.html").exists() and (tmp_path / "d" / "network.graphml").exists()
    assert len(list((tmp_path / "d" / "briefs").glob("*.html"))) == 19
    page = (tmp_path / "d" / "index.html").read_text(encoding="utf-8")
    assert "invented" in page and "nothing is ever sent automatically" in page
    assert "The startup gives" in page and "The engine finds" in page


def test_writing_commands_refuse_the_committed_fixtures(capsys):
    with pytest.raises(SystemExit, match="committed demo fixtures"):
        main(["forget", "P003", "--yes"])
    with pytest.raises(SystemExit, match="committed demo fixtures"):
        main(["resolve", "--write"])


def test_forget_needs_confirmation_and_works_on_a_copy(capsys, tmp_path):
    d = tmp_path / "data"
    shutil.copytree(DEMO, d)
    with pytest.raises(SystemExit, match="--yes"):
        main(["--data", str(d), "forget", "P012"])
    main(["--data", str(d), "forget", "P012", "--yes"])
    assert "P012" not in (d / "people.csv").read_text(encoding="utf-8")
    assert "P012" not in (d / "links.csv").read_text(encoding="utf-8")


def test_calibrate_plan_and_fit(capsys, tmp_path):
    d = tmp_path / "data"
    shutil.copytree(DEMO, d)
    run(capsys, "--data", str(d), "calibrate", "plan", "--n", "10")
    assert (d / "rating_requests.csv").exists()
    _, out = run(capsys, "--data", str(d), "calibrate", "fit")
    # 7 demo ratings free one parameter (linkedin); Brier improves but ranking gets worse,
    # so the safeguard refuses to recommend it, and scoring.yaml is untouched.
    assert "Not recommended" in out and "AUC" in out
    assert (d / "scoring.proposed.yaml").exists()


def test_showcase_community_is_reproducible_and_valid(capsys, tmp_path):
    from deshgraph.cli import SHOWCASE_DATA
    from deshgraph.showcase import build
    from deshgraph.store import load_dataset

    stats = build(DEMO, tmp_path / "s")
    assert stats["people"] > 100
    for f in ("people.csv", "links.csv", "asks.csv", "ratings.csv"):
        assert (tmp_path / "s" / f).read_text(encoding="utf-8").splitlines() == (SHOWCASE_DATA / f).read_text(encoding="utf-8").splitlines()
    code, out = run(capsys, "--data", str(SHOWCASE_DATA), "validate")
    assert code == 0
    # the 20 hand-built people are unchanged, so the brief's example still holds
    _, out = run(capsys, "--data", str(SHOWCASE_DATA), "path", "P001", "P014")
    assert "estimate 0.30" in out
    assert set(load_dataset(DEMO).people) <= set(load_dataset(SHOWCASE_DATA).people)
