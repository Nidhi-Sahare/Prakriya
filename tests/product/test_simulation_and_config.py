import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from prakriya.assembly import AssemblyEngine, EngineConfig
from prakriya.assembly.simulation import Timeline
from prakriya.schemas import AssemblyPlan
from prakriya.settings import DEFAULT_CONFIG, load_settings

ROOT = Path(__file__).parents[2]


def test_timeline_is_deterministic_and_monotonic():
    a = Timeline(fps=5).add("attach", 1.0).idle(0.4).drain()
    b = Timeline(fps=5).add("attach", 1.0).idle(0.4).drain()
    assert a == b and [o.t for o in a] == sorted(o.t for o in a) and len(a) == 7
    with pytest.raises(ValueError):
        Timeline(fps=0)


def test_example_plan_is_valid_and_trackable():
    plan = AssemblyPlan.model_validate(json.loads((ROOT / "examples" / "side_table_plan.json").read_text()))
    e = AssemblyEngine(plan)
    assert not [i for i in e.plan_issues if i.severity.value != "note"]
    assert all(s["tracking"] == "camera" for s in e.start() and e.state()["steps"])


def test_example_script_runs_a_complete_simulated_session():
    r = subprocess.run([sys.executable, str(ROOT / "examples" / "simulate_session.py")], capture_output=True,
                       text=True, cwd=str(ROOT), timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "SIMULATED session" in r.stdout and "Session status: completed" in r.stdout
    assert "can't verify the physical result" in r.stdout


def test_settings_file_matches_dataclass_defaults():
    assert EngineConfig.from_dict(load_settings()["assembly"]) == EngineConfig()
    assert set(yaml.safe_load(DEFAULT_CONFIG.read_text())["assembly"]) == set(EngineConfig().to_dict())


def test_config_rejects_unknown_and_invalid_values():
    with pytest.raises(ValueError):
        EngineConfig.from_dict({"mystery": 1})
    with pytest.raises(ValueError):
        EngineConfig.from_dict({"min_confidence": "high"})
    with pytest.raises(ValueError):
        EngineConfig.from_dict({"min_confidence": True})
    with pytest.raises(ValueError):
        EngineConfig(min_confidence=1.5)
    assert EngineConfig.from_dict({"undo_depth": 3.0}).undo_depth == 3


def test_thresholds_actually_change_behaviour():
    plan = AssemblyPlan.model_validate(json.loads((ROOT / "examples" / "side_table_plan.json").read_text()))
    stream = Timeline().add("pick up", 1.0, confidence=0.7).drain()
    lenient, strict = AssemblyEngine(plan, EngineConfig(min_confidence=0.5)), AssemblyEngine(plan, EngineConfig(min_confidence=0.8))
    lenient.start(), strict.start()
    assert any(o.credited for o in lenient.observe_many(stream))
    assert not any(o.credited for o in strict.observe_many(stream))
