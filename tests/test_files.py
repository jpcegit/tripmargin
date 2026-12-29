import json
from decimal import Decimal as D
from html.parser import HTMLParser
from pathlib import Path

import pytest

from tripmargin import INSIDE, SettingsError, check, read
from tripmargin.cli import main
from tripmargin.readers import from_csv, from_dyr, from_epri, from_json
from tripmargin.report import as_html, as_json, as_text

ROOT = Path(__file__).parents[1]
EXAMPLE = ROOT / "examples" / "solar_plant.json"


def one(**stage):
    return json.dumps({"name": "x", "type": "other", "stages": [
        {"name": "a", "quantity": "voltage", "side": "over", "pickup": 1.3, "delay_s": 1, **stage}]})


def test_json_numbers_stay_exact():
    assert from_json(one(pickup=1.1)).stages[0].pickup == D("1.1")


@pytest.mark.parametrize("text,words", [
    ("{", "JSON"),
    ("[]", "one plant"),
    ('{"type": "other"}', "stages"),
    ('{"stages": []}', "--type"),
    ('{"type": "other", "stages": []}', "no protection stages"),
    (one(delay=1), "don't know: delay"),
    (one(pickup="high"), "number"),
    (one(pickup=None), "number"),
    (one(pickup=True), "number"),
    (one(enabled="maybe"), "true or false"),
    ('{"type":"other","stages":[{"name":"a","quantity":"voltage","pickup":1.3,"delay_s":1}]}', "'over' or 'under'"),
    ('{"type":"other","stages":[{"name":"a","quantity":"voltage","side":"over","pickup":1.3}]}', "delay_s is missing"),
    ('{"type":"other","stages":[{"name":"a","quantity":"voltage","side":"over","pickup":NaN,"delay_s":1}]}', "finite"),
    ('{"type":"other","voltage_offsets":{"inverter":[0.1]},"stages":[]}', "two numbers"),
])
def test_json_mistakes(text, words):
    with pytest.raises(SettingsError, match=words):
        from_json(text)


def test_csv():
    plant = from_csv("name,quantity,side,pickup,delay_s,window_s\nA,voltage,under,0.88,3,\n\nB,frequency,over,62,1,0.1\n", "p", "wind")
    assert [s.name for s in plant.stages] == ["A", "B"]
    assert plant.stages[0].window is None and plant.stages[1].window == D("0.1")
    with pytest.raises(SettingsError, match="more values"):
        from_csv("name,quantity\nA,voltage,9\n", "p", "wind")
    with pytest.raises(SettingsError, match="--type"):
        from_csv("name,quantity,side,pickup,delay_s\nA,voltage,under,0.88,3\n")


DYR = """// a comment
 1 'GENCLS' 1 0 0 /
 2   'VTGTPAT'         2        1  '1 '
         0.75000       1.25000       0.1 0.08        / trailing / words
 1 'FRQTPAT', 2, 1, '1 ', 57.300, 61.680, 0.0, 0.001 /
 3 'VTGTPAT' 9 1 '/' 0.0 99.0 0.1 0.08 /
"""


def test_dyr():
    plant = from_dyr(DYR, "p", "other", ("2",))
    assert [(s.quantity, s.side, str(s.pickup), str(s.delay)) for s in plant.stages] == [
        ("voltage", "under", "0.75000", "0.1"), ("voltage", "over", "1.25000", "0.1"),
        ("frequency", "under", "57.300", "0.0"), ("frequency", "over", "61.680", "0.0"),
    ]
    assert plant.stages[0].location == "high_side"
    assert from_dyr(DYR, "p", "other").stages[0].location == "bus 2"
    with pytest.raises(SettingsError, match="should have 7"):
        from_dyr("1 'VTGTPAT' 2 1 '1' 0.7 1.2 0.1 /", "p", "other")
    with pytest.raises(SettingsError, match="found no"):
        from_dyr("1 'GENCLS' 1 0 0 /", "p", "other")


def test_epri():
    text = "PARAMETER,VALUE\nOV2_TRIP_V-AS,1.2\nOV2_TRIP_T-AS,0.16\nUF1_TRIP_F-AS,58.5\nUF1_TRIP_T-AS,300\n"
    plant = from_epri(text, "p", "other")
    assert {s.name: (str(s.pickup), str(s.delay)) for s in plant.stages} == {"OV2": ("1.2", "0.16"), "UF1": ("58.5", "300")}
    assert "60 kV" in plant.warnings[0]
    with pytest.raises(SettingsError, match="no time"):
        from_epri("OV2_TRIP_V-AS,1.2\n", "p", "other")


def test_example_reports():
    outcome = check(read(EXAMPLE))
    text, data = as_text(outcome), json.loads(as_json(outcome))
    assert outcome.status == INSIDE and "4 reach into the zone" in text
    assert data["status"] == "inside" and len(data["stages"]) == 8


def test_html_is_escaped_and_well_formed():
    plant = from_json(one(name="<script>alert(1)</script>").replace('"x"', '"<b>&"'))
    page = as_html(check(plant))
    assert "<script" not in page and "<b>" not in page

    class Balance(HTMLParser):
        def __init__(self):
            super().__init__()
            self.stack = []

        def handle_starttag(self, tag, attrs):
            if tag not in ("meta", "br"):
                self.stack.append(tag)

        def handle_startendtag(self, tag, attrs):
            pass

        def handle_endtag(self, tag):
            assert self.stack.pop() == tag

    parser = Balance()
    parser.feed(as_html(check(read(EXAMPLE))))
    assert parser.stack == []


def test_command_line(tmp_path, capsys):
    good = tmp_path / "good.json"
    good.write_text(one(), encoding="utf-8")
    edge = tmp_path / "edge.json"
    edge.write_text(one(pickup=1.2, delay_s=0.5), encoding="utf-8")
    unknown = tmp_path / "unknown.json"
    unknown.write_text(one(location="inverter"), encoding="utf-8")
    assert main(["check", str(EXAMPLE)]) == 1
    assert main(["check", str(good)]) == 0
    assert main(["check", str(edge)]) == 0
    assert main(["check", str(edge), "--strict"]) == 1
    assert main(["check", str(unknown)]) == 3
    assert main(["check", str(unknown), "--voltage-offset", "inverter=0,0.05"]) == 0
    assert main(["check", str(unknown), "--voltage-offset", "inverter"]) == 2
    assert main(["check", str(tmp_path / "missing.json")]) == 2
    page = tmp_path / "out.html"
    assert main(["check", str(good), "--report", "html", "-o", str(page)]) == 0
    assert page.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
    assert main(["zone", "--type", "wind"]) == 0
    assert "stay on for 2.5 s" in capsys.readouterr().out
