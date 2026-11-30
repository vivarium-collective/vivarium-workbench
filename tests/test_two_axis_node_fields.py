"""The shared two-axis node derivation (study_ontology.two_axis_node_fields).

Both the investigation GRAPH builder and the DETAIL endpoint's study builder call this one
helper, so the DAG cards (rendered from the detail payload) and the graph can never diverge on
parked/synthesis again — the split that produced parked-as-pending (#1551) and the synthesis
"Completed · pending" (#1552) on the cards even after both were fixed in the graph builder.
"""
from vivarium_workbench.lib.study_ontology import two_axis_node_fields as f


def test_parked_not_yet_started_reads_parked():
    r = f({"name": "s", "status": "planned", "parked": True, "kind": "refinement"})
    assert r["execution_status"] == "parked" and r["parked"] is True


def test_parked_is_overridden_by_executed_status():
    # a study that actually ran keeps its execution status though still flagged parked
    r = f({"name": "s", "status": "complete", "parked": True})
    assert r["execution_status"] == "completed" and r["parked"] is True


def test_synthesis_verdict_seeded_from_terminal_authored_confidence():
    r = f({"name": "s", "kind": "synthesis", "status": "complete", "confidence": "Accepted"})
    assert r["verdict"] == "supported" and r["verdict_source"] == "derived"
    assert f({"name": "s", "kind": "synthesis", "status": "complete",
              "confidence": "Refuted"})["verdict"] == "refuted"


def test_non_synthesis_accepted_confidence_stays_pending():
    r = f({"name": "s", "status": "complete", "confidence": "Accepted"})
    assert r.get("verdict") is None


def test_kind_is_carried_through():
    assert f({"name": "s", "kind": "synthesis"}).get("kind") == "synthesis"
    assert "kind" not in f({"name": "s"})


def test_parked_node_carries_hypothesis_as_predicted_direction():
    # A not-yet-investigated parked study has no claim/finding, so the card falls
    # back to its authored hypothesis (the predicted direction) instead of a
    # generic "future direction" label.
    r = f({"name": "s", "status": "planned", "parked": True,
           "hypothesis": "  Low-copy noise defeats a smooth RHS fit.  "})
    assert r["execution_status"] == "parked"
    assert r["hypothesis"] == "Low-copy noise defeats a smooth RHS fit."


def test_executed_parked_study_omits_hypothesis():
    # parked flag but the study actually ran -> it shows its real status + claim,
    # not the predicted direction, so no hypothesis is surfaced.
    r = f({"name": "s", "status": "complete", "parked": True,
           "hypothesis": "Low-copy noise defeats a smooth RHS fit."})
    assert r["execution_status"] == "completed"
    assert "hypothesis" not in r


def test_non_parked_planned_study_omits_hypothesis():
    # an active (non-parked) study's direction comes from its claim/findings, not
    # a surfaced hypothesis.
    r = f({"name": "s", "status": "planned", "hypothesis": "X exceeds Y."})
    assert "hypothesis" not in r


def test_scaffold_with_hypothesis_prose_stays_pending_not_refuted():
    # vivarium-workbench#1173: a scaffolded, not-yet-started study (draft, pending
    # gate, no findings, no authored verdict) whose placeholder report.verdict /
    # study_card.status prose happens to contain "fail"/"refut"/"contradict" must
    # NOT be text-parsed into a phantom "Refuted" verdict — it has no evidence yet.
    scaffold = {"name": "s", "status": "draft", "gate_status": "pending", "findings": []}
    assert f(scaffold)["execution_status"] == "planned"
    assert f(scaffold).get("verdict") is None

    hyp = dict(scaffold, report={"verdict": "flagellar export may fail under spatial constraint"})
    assert f(hyp).get("verdict") is None  # was "refuted"

    card = dict(scaffold, study_card={"status": "prediction: transport may contradict baseline"})
    assert f(card).get("verdict") is None

    seeded = dict(scaffold, report={"verdict": "not-yet-run"})
    assert f(seeded).get("verdict") is None


def test_genuinely_refuted_study_still_reads_refuted():
    # The guard is scoped to not-yet-started studies: a study that actually ran to
    # a terminal result keeps surfacing its verdict, including from report prose.
    authored = {"name": "s", "status": "evaluated", "verdict": "refuted"}
    assert f(authored)["verdict"] == "refuted"

    ran = {"name": "s", "status": "evaluated", "gate_status": "failed",
           "report": {"verdict": "Refuted — the model contradicts the data"}}
    assert f(ran)["verdict"] == "refuted"

    # A study with recorded findings is evaluated even if lifecycle lags.
    with_findings = {"name": "s", "status": "draft", "findings": [{"id": "f1"}],
                     "report": {"verdict": "Supported; reproduces the card"}}
    assert f(with_findings)["verdict"] == "supported"


def test_graph_and_detail_builders_use_the_same_helper(tmp_path):
    """Parity: a parked study's node from build_investigation_graph and its study entry from
    build_iset_detail agree on execution_status + parked (both route through the helper)."""
    import yaml
    from vivarium_workbench.lib.investigation_graph_views import build_investigation_graph
    from vivarium_workbench.lib.report_views import build_iset_detail
    (tmp_path / "workspace.yaml").write_text("name: ws\n")
    inv = tmp_path / "investigations" / "demo"; inv.mkdir(parents=True)
    inv.joinpath("investigation.yaml").write_text(yaml.safe_dump({"name": "demo", "studies": ["p1"]}))
    sd = tmp_path / "studies" / "p1"; sd.mkdir(parents=True)
    sd.joinpath("study.yaml").write_text(yaml.safe_dump(
        {"schema_version": 4, "name": "p1", "status": "planned", "parked": True, "kind": "refinement",
         "hypothesis": "A conserved moiety makes the regression ill-conditioned."}))
    gnode = {n["slug"]: n for n in build_investigation_graph(tmp_path, "demo")[0]["studies"]}["p1"]
    detail = build_iset_detail(tmp_path, "demo")
    dstudy = {s["name"]: s for s in (detail.get("studies") or [])}["p1"]
    assert gnode["execution_status"] == dstudy["execution_status"] == "parked"
    assert gnode.get("parked") == dstudy.get("parked") is True
    # The parked predicted-direction (hypothesis) must reach BOTH the graph node and
    # the detail payload — the detail main path cherry-picks keys, so a missing
    # passthrough there is exactly how the card would fall back to a generic label.
    assert gnode.get("hypothesis") == dstudy.get("hypothesis") \
        == "A conserved moiety makes the regression ill-conditioned."
