import sys
from pathlib import Path

import pytest

BENCH = Path(__file__).parents[1] / "benchmarks"
sys.path.insert(0, str(BENCH))
from run import run  # noqa: E402


@pytest.mark.parametrize("name", sorted(p.name for p in BENCH.glob("*settings.json")))
def test_nothing_that_acted_in_a_real_disturbance_is_called_clear(name):
    results = run(BENCH / name)
    acted = [(c["id"], r.status) for c, r in results if c["acted"]]
    assert acted
    assert [x for x in acted if x[1] == "clear"] == []
