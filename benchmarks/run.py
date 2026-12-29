"""Check every published setting and print what the tool says beside what NERC said.

    python benchmarks/run.py benchmarks/published_settings.json
"""

import json
import sys
from pathlib import Path

from tripmargin import check
from tripmargin.check import INSIDE, LABELS
from tripmargin.readers import from_json


def run(path: Path) -> list[tuple[dict, object]]:
    cases = json.loads(path.read_text(encoding="utf-8"))["settings"]
    results = []
    for case in cases:
        plant = {"name": case["id"], "type": case.get("type", "other"), "stages": [{"name": case["id"], **case["stage"]}]}
        results.append((case, check(from_json(json.dumps(plant))).results[0]))
    return results


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("published_settings.json")
    results = run(path)
    said = {True: "acted", False: "put in afterwards", None: "report doesn't say"}
    print("| Setting | What it is | In the report | tripmargin |")
    print("|---|---|---|---|")
    for case, result in results:
        stage = result.stage
        what = f"{stage.quantity.replace('_', ' ')} {'blocks' if stage.action == 'block' else 'trips'} {stage.setting}"
        print(f"| {case['id']} | {what} | {said[case['acted']]} | {LABELS[result.status].lower()} |")
    acted = [r for c, r in results if c["acted"]]
    flagged = sum(r.status == INSIDE for r in acted)
    clear = sum(r.status == "clear" for r in acted)
    print(f"\nOf {len(acted)} settings that acted in a real disturbance: {flagged} inside the zone, "
          f"{len(acted) - flagged - clear} on the edge or not settled, {clear} called clear.")


if __name__ == "__main__":
    main()
