"""Put exact Year 1 assignments first without changing the other queue order."""
import argparse
from pathlib import Path

from inventory import normalize
from sources import edition_recipe, read

HERE = Path(__file__).resolve().parent


def prioritize(queue, inventory, catalog):
    year_one = {}
    for work in inventory:
        key = f"{normalize(work['author'])}|{normalize(work['title'])}"
        for assignment in work["assignments"]:
            if assignment["year"] == 1:
                year_one[(key, normalize(assignment["selection"]))] = assignment["order"]

    def order(item):
        details = catalog(item) or {}
        key = "|".join(normalize(field) for field in details.get("key", "").split("|"))
        position = year_one.get((key, normalize(details.get("selection"))))
        return (0, position) if position is not None else (1, 0)

    return sorted(queue, key=order)


def inventory_for(root):
    source = root / "inventory.json"
    return read(source) if source.exists() else []


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    root = parser.parse_args().root
    defaults = HERE / "editions.json"
    generated = sorted(path.stem for path in (root / "generated-editions").glob("*.json"))
    editions = dict.fromkeys([*read(defaults), *generated])
    print("\n".join(prioritize(editions, inventory_for(root), lambda edition: edition_recipe(root, defaults, edition))))
