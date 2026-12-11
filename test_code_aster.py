#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What can be checked about this package, with and without Code_Aster in the room.

Without it: the command files each analysis writes, the join between Code_Aster's
nodes and gmsh's, that a machine with no Code_Aster is told what to do, the
measurements in PartCAD's names and units, which findings name the `limit` a
part's own validation replaces, and the shape of each analysis's answer with the
study faked.

With it -- in this package's image, or on a workstation with Code_Aster, gmsh and
build123d -- the example cantilever is analysed three ways and its measurements
compared with its closed forms, and the fixtures' reaction with what they hold.

Run with `pytest` from this directory, beside an installed `partcad` (for the
sandbox helpers the scripts import; see `conftest.py`).
"""

import math
import os

import numpy
import pytest

support = pytest.importorskip("cae_support", reason="needs a partcad with wrappers/cae_support.py")

import code_aster_common as aster  # noqa: E402
import dynamic_code_aster  # noqa: E402
import fea_code_aster  # noqa: E402
import thermal_code_aster  # noqa: E402


def test_a_machine_with_no_code_aster_is_told_what_to_install(monkeypatch):
    monkeypatch.delenv(aster.RUN_ASTER_ENV, raising=False)
    monkeypatch.setattr(aster.shutil, "which", lambda _name: None)
    monkeypatch.setattr(aster, "DIRECTORIES", ())
    monkeypatch.setattr(aster.sys, "prefix", "/nonexistent")
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    with pytest.raises(support.ToolMissing) as raised:
        aster.find_run_aster()
    message = str(raised.value)
    assert "dockerImage:" in message
    assert "conda install -c conda-forge code-aster" in message
    assert aster.RUN_ASTER_ENV in message


def test_fields_are_joined_to_the_mesh_by_position():
    class Mesh:
        coordinates = numpy.array([[0.0, 0.0, 0.0], [0.1, 0.0, 0.0], [0.0, 0.1, 0.0]])
        extent = 0.1

    # Code_Aster's own order, printed to fewer digits.
    answer = {"coordinates": [[0.1, 0.0, 0.0], [0.0, 0.1000000001, 0.0], [0.0, 0.0, 0.0]], "t": [1.0, 2.0, 3.0]}
    assert aster.by_position(answer, "t", Mesh()) == [3.0, 1.0, 2.0]


def test_a_load_is_a_face_force_along_minus_z():
    comm = fea_code_aster._comm({"self_weight": False}, {"FIX0": [1]}, {"LOAD0": [2]}, [{"load": 100.0, "area": 100.0}])
    assert "FORCE_FACE=(_F(GROUP_MA='LOAD0', FZ=-1000000),)" in comm
    assert "DDL_IMPO=_F(GROUP_MA=('FIX0'), DX=0.0, DY=0.0, DZ=0.0)" in comm
    assert "PESANTEUR" not in comm


def test_a_load_with_a_direction_is_a_face_force_along_it():
    comm = fea_code_aster._comm(
        {"self_weight": False}, {"FIX0": [1]}, {"LOAD0": [2]}, [{"load": 5.0, "force": [3.0, 0.0, -4.0], "area": 1.0}]
    )
    # 3 N and -4 N over 1 mm^2; nothing along Y, so no FY at all.
    assert "FORCE_FACE=(_F(GROUP_MA='LOAD0', FX=3000000, FZ=-4000000),)" in comm


def test_the_part_is_weighed_under_the_gravity_it_states():
    comm = fea_code_aster._comm({"gravity": [0.0, -6.0, -8.0]}, {"FIX0": [1]}, {}, [])
    assert "PESANTEUR=_F(GRAVITE=10, DIRECTION=(0, -0.6, -0.8))" in comm
    assert "_F(CHARGE=weight)" in comm
    # Nought weighs nothing; no gravity stated is 9.81 down -Z.
    assert "PESANTEUR" not in fea_code_aster._comm({"gravity": [0, 0, 0]}, {"FIX0": [1]}, {}, [])
    assert "GRAVITE=9.81, DIRECTION=(0, 0, -1)" in fea_code_aster._comm({}, {"FIX0": [1]}, {}, [])


def test_the_fea_file_type_says_it_reads_a_direction_and_a_gravity():
    import yaml

    with open(os.path.join(os.path.dirname(__file__), "partcad.yaml"), encoding="utf-8") as f:
        declared = yaml.safe_load(f)["cae"]["fea"]
    assert sorted(declared["reads"]) == ["force", "gravity"]


def test_the_modal_study_asks_for_the_lowest_modes():
    comm = dynamic_code_aster._comm({}, {"FIX0": [1]}, 4)
    assert 'OPTION="PLUS_PETITE", CALC_FREQ=_F(NMAX_FREQ=4)' in comm


def test_the_thermal_study_holds_heats_and_cools():
    comm = thermal_code_aster._comm(
        {"ambient_temperature": 25.0},
        {"TEMP0": [1]},
        [{"temperature": 20.0}],
        {"HEAT0": [2]},
        [{"heat": 1.0, "area": 100.0}],
        {"CONV0": [3]},
        [{"convection": 10.0}],
    )
    assert "TEMP_IMPO=(_F(GROUP_MA='TEMP0', TEMP=20),)" in comm
    assert "FLUX_REP=(_F(GROUP_MA='HEAT0', FLUN=10000),)" in comm
    assert "ECHANGE=(_F(GROUP_MA='CONV0', COEF_H=10, TEMP_EXT=25),)" in comm
    assert 'TYPE_CALCUL="STAT"' in comm


def test_nothing_held_is_said_rather_than_solved():
    for module in (fea_code_aster, dynamic_code_aster):
        result = module.process("/nonexistent.glb", {"boundary": []})
        assert result["success"] is False and "holds nothing" in result["exception"]


def _here():
    try:
        aster.find_run_aster()
        return True
    except support.ToolMissing:
        return False


needs_code_aster = pytest.mark.skipif(not _here(), reason="needs Code_Aster")


# The cantilever's two ends: a 100x10x10 mm bar along X, centred on the origin.
ROOT = {"port": "root", "location": [[-50, 0, 0], [0, 0, 1], 0]}
TIP = {"port": "tip", "location": [[50, 0, 0], [0, 0, 1], 0]}


def _cantilever(analysis, **overrides):
    build123d = pytest.importorskip("build123d")
    pytest.importorskip("gmsh")
    boundary = {
        "fea": [dict(ROOT, fix=True, load=0.0), dict(TIP, fix=False, load=100.0)],
        "dynamic": [dict(ROOT, fix=True)],
        "thermal": [
            dict(ROOT, temperature=20.0, heat=None, convection=None),
            dict(TIP, temperature=None, heat=1.0, convection=None),
        ],
    }[analysis]
    request = {
        "analysis": analysis,
        "wrapped": build123d.Box(100, 10, 10).wrapped,
        "boundary": boundary,
        "youngs_modulus": 2.0e11,
        "poissons_ratio": 0.3,
        "density": 7850,
        "self_weight": False,
        "mesh_size": 0.03,
        "mesh_order": 2,
        "conductivity": 50.0,
        "modes": 2,
    }
    request.update(overrides)
    assert support.prepare(request) == []
    return request


@needs_code_aster
def test_the_cantilever_deflects_as_a_beam(tmp_path):
    result = fea_code_aster.process(str(tmp_path / "c.glb"), _cantilever("fea"))
    assert result["success"], result.get("exception")
    assert "warnings" not in result
    deflection = float(result["notes"][0].split("peak displacement ")[1].split()[0])
    assert deflection == pytest.approx(0.2016, rel=0.01)

    measured = result["measurements"]
    assert sorted(measured) == ["peak_displacement", "peak_von_mises", "reaction"]
    # The summary says the same numbers, in the same units.
    assert measured["peak_displacement"] == pytest.approx(deflection, rel=1e-3)
    assert "%.4g MPa" % measured["peak_von_mises"] in result["notes"][0]
    # About the 60 MPa a beam bends at its root under 100 N on 100 mm, M c / I;
    # the held corners concentrate it, by as much as the mesh resolves.
    assert measured["peak_von_mises"] == pytest.approx(60.0, rel=0.15)
    # Weightless, the fixture holds the bar with exactly the 100 N it carries:
    # equilibrium, whatever the mesh.
    assert measured["reaction"] == pytest.approx(100.0, rel=1e-6)


@needs_code_aster
def test_the_fixtures_hold_the_load_and_the_weight_once(tmp_path):
    """The reaction balances a load along its own direction plus the bar's weight -- each held node counted once.

    The root is held twice over, by two ports on the same face, so every node
    there is in both fixed groups: counted twice, the reaction would come back
    double. A coarse mesh, since equilibrium does not care.
    """
    request = _cantilever(
        "fea",
        boundary=[
            dict(ROOT, fix=True, load=0.0),
            dict(ROOT, port="root-again", fix=True, load=0.0),
            dict(TIP, fix=False, load=50.0, force=[30.0, 0.0, -40.0]),
        ],
        self_weight=True,
        mesh_size=0.1,
    )
    result = fea_code_aster.process(str(tmp_path / "c.glb"), request)
    assert result["success"], result.get("exception")
    weight = 7850 * (0.1 * 0.01 * 0.01) * 9.81
    assert result["measurements"]["reaction"] == pytest.approx(math.hypot(30.0, 40.0 + weight), rel=1e-6)


@needs_code_aster
def test_the_cantilever_rings_as_a_beam(tmp_path):
    result = dynamic_code_aster.process(str(tmp_path / "c.glb"), _cantilever("dynamic"))
    assert result["success"], result.get("exception")
    assert "warnings" not in result
    first = float(result["notes"][0].split("Natural frequencies ")[1].split(",")[0])
    expected = 1.875104**2 / (2 * math.pi * 0.1**2) * math.sqrt(2.0e11 * 0.01**4 / 12 / (7850 * 1e-4))
    assert first == pytest.approx(expected, rel=0.01)

    measured = result["measurements"]
    assert sorted(measured) == ["first_frequency", "frequencies"]
    # As many as were asked for, lowest first: the square section's two
    # bending planes, a hair apart.
    assert len(measured["frequencies"]) == 2
    assert measured["frequencies"] == sorted(measured["frequencies"])
    assert measured["first_frequency"] == measured["frequencies"][0]
    assert measured["first_frequency"] == pytest.approx(expected, rel=0.01)


@needs_code_aster
def test_the_cantilever_warms_as_a_rod(tmp_path):
    result = thermal_code_aster.process(str(tmp_path / "c.glb"), _cantilever("thermal"))
    assert result["success"], result.get("exception")
    assert "warnings" not in result
    hottest = float(result["notes"][0].split(" C to ")[1].split(" C")[0])
    assert hottest == pytest.approx(40.0, rel=1e-3)

    measured = result["measurements"]
    assert sorted(measured) == ["min_temperature", "peak_temperature"]
    # Celsius in, Celsius out: the coldest point is the root, held at 20 C,
    # where the heat leaves; the tip is 20 K above it, 1 W through 100 mm of
    # steel's conductivity.
    assert measured["min_temperature"] == pytest.approx(20.0, abs=1e-6)
    assert measured["peak_temperature"] == pytest.approx(40.0, rel=1e-3)
    assert measured["min_temperature"] <= measured["peak_temperature"]


# What the colours stand for


def test_the_allowable_is_the_yield_strength_over_the_safety_factor():
    assert fea_code_aster._allowable({"yield_strength": 3.0e8, "safety_factor": 2.0}) == pytest.approx(1.5e8)
    assert fea_code_aster._allowable({}) == pytest.approx(2.5e8 / 1.5)


def test_by_default_the_colours_run_to_the_runs_own_peak():
    """The picture this implementation has always drawn."""
    assert fea_code_aster._top({"yield_strength": 5.0e7}) is None
    assert fea_code_aster._top({"yield_strength": 5.0e7, "scale_to_allowable": "false"}) is None


@pytest.mark.parametrize("flag", [True, "true", "yes", 1])
def test_scaled_to_the_allowable_the_top_of_the_ramp_is_the_allowable(flag):
    request = {"yield_strength": 5.0e7, "safety_factor": 1.25, "scale_to_allowable": flag}
    assert fea_code_aster._top(request) == pytest.approx(4.0e7)


def test_the_scale_is_declared_off_so_the_picture_does_not_change_under_anyone():
    import yaml

    config = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), "partcad.yaml")))
    assert config["cae"]["fea"]["scale_to_allowable"] is False


def test_the_summary_gives_the_peak_as_a_share_of_the_allowable():
    line = fea_code_aster._summary(1.0e8, 0.5, 1234, {"yield_strength": 3.0e8, "safety_factor": 1.5})
    assert "50% of the allowable 200 MPa" in line
    assert "1234 elements" in line


def test_a_yield_strength_of_nought_is_said_rather_than_divided_by():
    """The summary is said after the solve: a ZeroDivisionError there would lose the run."""
    line = fea_code_aster._summary(1.0e8, 0.5, 1234, {"yield_strength": 0})
    assert "not positive" in line
    # Nothing to scale the colours against: the run's own peak, not one colour.
    assert fea_code_aster._top({"yield_strength": 0, "scale_to_allowable": True}) is None


# What a part's 'validation:' reads


def test_the_fea_measurements_are_partcads_names_in_partcads_units():
    """N, mm and MPa, as plain floats: the stress leaves the Pa the study works in, and the reaction is a magnitude."""
    measured = fea_code_aster._measurements(numpy.float64(5.83e7), numpy.float32(0.1655), numpy.array([3.0, 0.0, -4.0]))
    assert measured == {
        "peak_von_mises": pytest.approx(58.3),
        "peak_displacement": pytest.approx(0.1655),
        "reaction": pytest.approx(5.0),
    }
    assert all(type(value) is float for value in measured.values())


def test_the_fea_study_asks_for_the_reactions_and_the_nodes_each_fixture_holds():
    comm = fea_code_aster._comm({"self_weight": False}, {"FIX0": [1], "FIX1": [2]}, {}, [])
    assert 'FORCE=("REAC_NODA",)' in comm
    assert '"reaction": nodal(result.getField("REAC_NODA", 1), ["DX", "DY", "DZ"])' in comm
    assert "mesh.getNodesFromCells(name)] for name in ['FIX0', 'FIX1']" in comm


# 'REAC_NODA' at five nodes, in Code_Aster's order: the four held ones carry
# what holds the part, (-4, 0, 10) N between them. The fifth is held by nothing,
# and what is written there is not the fixtures' to answer for.
REAC_NODA = [[-0.5, 0.25, 1.5], [-1.5, -0.25, 6.5], [-1.5, 0.25, 6.5], [-0.5, -0.25, -4.5], [9.0, 9.0, 9.0]]


def test_the_reaction_is_what_the_held_nodes_carry():
    assert fea_code_aster._reaction(REAC_NODA, [[0, 1], [2, 3]]) == pytest.approx([-4.0, 0.0, 10.0])


def test_a_node_two_fixtures_share_is_counted_once():
    """Two ports close together reach some of the same nodes; the force at one is not held twice."""
    assert fea_code_aster._reaction(REAC_NODA, [[0, 1, 2], [1, 2, 3]]) == pytest.approx([-4.0, 0.0, 10.0])
    assert fea_code_aster._reaction(REAC_NODA, []) == [0.0, 0.0, 0.0]


def test_the_frequencies_are_reported_lowest_first():
    """Whatever order they came in: 'mode 1' is the lowest, and it is the first frequency."""
    frequencies = dynamic_code_aster._lowest_first([4877.7, 813.27, numpy.float64(813.25)])
    assert frequencies == [813.25, 813.27, 4877.7]
    measured = dynamic_code_aster._measurements(frequencies)
    assert measured == {"first_frequency": 813.25, "frequencies": [813.25, 813.27, 4877.7]}
    assert all(type(value) is float for value in [measured["first_frequency"]] + measured["frequencies"])
    # Found none, measured nothing -- rather than a first frequency of nought.
    assert dynamic_code_aster._measurements([]) == {}


def test_the_modal_study_draws_the_lowest_mode_whatever_its_place():
    """The tail of the command file, run against modes stored out of order: the shape exported is the lowest's."""
    comm = dynamic_code_aster._comm({}, {"FIX0": [1]}, 3)
    tail = comm[comm.index("_found = ") :]

    class Modes:
        def getAccessParameters(self):
            return {"FREQ": [4877.7, 813.25, 813.27], "NUME_ORDRE": [1, 2, 3]}

        def getField(self, name, order):
            return (name, order)

    scope = {"modes": Modes(), "nodal": lambda field, components: field}
    exec(tail, scope)
    assert scope["ANSWER"]["first_mode"] == ("DEPL", 2)
    assert scope["ANSWER"]["frequencies"] == [4877.7, 813.25, 813.27]


def test_the_thermal_measurements_are_the_extremes_in_celsius():
    measured = thermal_code_aster._measurements([20.0, numpy.float64(35.5), 40.0, 27.0])
    assert measured == {"peak_temperature": 40.0, "min_temperature": 20.0}
    assert all(type(value) is float for value in measured.values())
    assert thermal_code_aster._measurements([]) == {}


def test_a_steady_state_reads_no_heat_capacity():
    """'specific_heat' and 'density' made a 'RHO_CP' only a transient reads: the study is the same without them."""
    conditions = ({"TEMP0": [1]}, [{"temperature": 20.0}], {}, [], {}, [])
    plain = thermal_code_aster._comm({}, *conditions)
    assert "material = DEFI_MATERIAU(THER=_F(LAMBDA=50))" in plain
    assert thermal_code_aster._comm({"specific_heat": 1.0e9, "density": 1.0}, *conditions) == plain


# Which findings a part's own 'validation:' replaces


@pytest.mark.parametrize(
    "request_, peak_stress, peak_displacement, limit",
    [
        ({"yield_strength": 2.5e8}, 3.0e8, 0.1, "yield_strength"),
        ({"yield_strength": 2.5e8, "safety_factor": 1.5}, 2.0e8, 0.1, "safety_factor"),
        ({"max_displacement": 0.5}, 1.0e6, 0.6, "max_displacement"),
    ],
)
def test_every_finding_of_a_stress_threshold_names_it(request_, peak_stress, peak_displacement, limit):
    """What lets a part's own 'validation:' replace it: PartCAD does not fail a validated part over a 'limit'."""
    findings = fea_code_aster._verdict(peak_stress, peak_displacement, request_)
    assert [finding["limit"] for finding in findings] == [limit]


def test_a_frequency_threshold_s_finding_names_it():
    findings = dynamic_code_aster._verdict([80.0, 300.0], {"min_frequency": 100})
    assert [finding["limit"] for finding in findings] == ["min_frequency"]
    assert dynamic_code_aster._verdict([120.0], {"min_frequency": 100}) == []
    assert dynamic_code_aster._verdict([80.0], {}) == []


def test_a_temperature_threshold_s_finding_names_it():
    findings = thermal_code_aster._verdict(90.0, {"max_temperature": 85})
    assert [finding["limit"] for finding in findings] == ["max_temperature"]
    assert thermal_code_aster._verdict(80.0, {"max_temperature": 85}) == []
    assert thermal_code_aster._verdict(900.0, {}) == []


def test_a_port_that_covers_nothing_names_no_limit():
    """It says the study was not the one asked for, which no validation replaces."""
    assert "limit" not in aster.nothing_covered({"port": "tip"})


# What goes back, with the study faked: the shape of the answer without a solver


@pytest.fixture
def studied(monkeypatch):
    """Code_Aster and gmsh replaced by what they would have answered; set `studied["answer"]` to it."""

    class Mesh:
        element_count = 12

    answered = {}
    monkeypatch.setattr(aster, "mesh_part", lambda request, groups, work, order: Mesh())
    monkeypatch.setattr(aster, "run", lambda work, comm: answered["answer"])
    monkeypatch.setattr(aster, "by_position", lambda answer, name, mesh: answer[name])
    monkeypatch.setattr(aster, "draw", lambda *args, **kwargs: None)
    return answered


def _held(port="root"):
    return {"port": port, "fix": True, "load": 0.0, "faces": [{"index": 0}]}


def _nowhere():
    """A fixture whose port covers no surface: a finding that the numbers cannot be trusted."""
    return {"port": "nowhere", "fix": True, "load": 0.0, "faces": []}


def test_fea_answers_with_measurements_and_a_note_beside_its_findings(studied):
    studied["answer"] = {
        "displacement": [[0.0, 0.0, 0.0], [0.0, 0.0, -6.0e-4]],
        "von_mises": [[1.0e6], [2.0e8]],
        "reaction": [[0.0, 0.0, 100.0], [0.0, 0.0, 0.0]],
        "held": [[0]],
    }
    request = {
        "boundary": [_held(), _nowhere(), {"port": "tip", "load": 100.0, "area": 100.0, "faces": [{"index": 1}]}],
        "max_displacement": 0.5,
    }
    result = fea_code_aster.process("/nonexistent.glb", request)
    assert result["success"], result.get("exception")
    assert "warnings" not in result and result["notes"][0].startswith("Peak von Mises stress 200 MPa")
    # Measured whether or not the thresholds found anything, which they did.
    assert result["measurements"] == {
        "peak_von_mises": pytest.approx(200.0),
        "peak_displacement": pytest.approx(0.6),
        "reaction": pytest.approx(100.0),
    }
    assert [finding.get("limit") for finding in result["findings"]] == [None, "safety_factor", "max_displacement"]


def test_dynamic_answers_with_the_lowest_modes_asked_for_lowest_first(studied):
    studied["answer"] = {"frequencies": [900.0, 300.0, 600.0], "first_mode": [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0]]}
    result = dynamic_code_aster.process("/nonexistent.glb", {"boundary": [_held()], "modes": 2, "min_frequency": 400})
    assert result["success"], result.get("exception")
    assert "warnings" not in result and result["notes"][0].startswith("Natural frequencies 300, 600 Hz")
    assert result["measurements"] == {"first_frequency": 300.0, "frequencies": [300.0, 600.0]}
    assert [finding.get("limit") for finding in result["findings"]] == ["min_frequency"]


def test_thermal_answers_with_measurements_and_a_note_beside_its_findings(studied):
    studied["answer"] = {"temperature": [[20.0], [40.0], [31.0]]}
    request = {
        "boundary": [
            {"port": "root", "temperature": 20.0, "faces": [{"index": 0}]},
            {"port": "tip", "heat": 1.0, "area": 100.0, "faces": [{"index": 1}]},
            {"port": "nowhere", "convection": 10.0, "faces": []},
        ],
        "max_temperature": 35,
    }
    result = thermal_code_aster.process("/nonexistent.glb", request)
    assert result["success"], result.get("exception")
    assert "warnings" not in result and result["notes"][0].startswith("Temperature from 20 C to 40 C")
    assert result["measurements"] == {"peak_temperature": 40.0, "min_temperature": 20.0}
    assert [finding.get("limit") for finding in result["findings"]] == [None, "max_temperature"]
