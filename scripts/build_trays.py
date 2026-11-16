"""Generate the global tray library: python -m scripts.build_trays [printerId]

Writes library/trays/<pieceId>.stl and .step plus manifest.json. Every piece is checked, and every
pair of pieces is checked for mating, before anything is written; a failure writes nothing.
"""
import json
import sys
from pathlib import Path

from forge import tray

OUT = tray.ROOT / "library" / "trays"


def main(printer_id="generic-220"):
    from build123d import export_step, export_stl
    printer = tray.printers()[printer_id]            # the smallest supported bed decides what the library may contain
    catalogue = tray.bench_parts()
    specs = tray.default_specs(printer["fit_clearance_mm"])
    built, problems = [], []
    for s in specs:
        part = tray.build(s, printer["fit_clearance_mm"])
        problems += [f"{s['pieceId']}: {p}" for p in tray.check(s, part, printer, catalogue)]
        built.append((s, part))
    for i, (sa, a) in enumerate(built):
        for sb, b in built:
            problems += tray.check_pair(sa, a, sb, b)
    if problems:
        print("TRAY LIBRARY FAILED:\n  " + "\n  ".join(problems))
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    for s, part in built:
        export_stl(part, str(OUT / f"{s['pieceId']}.stl"))
        export_step(part, str(OUT / f"{s['pieceId']}.step"))
        print(f"  {s['pieceId']}: {s['bbox']} mm, {s['volume_cm3']} cm3")
    manifest = {"standard": tray.STANDARD, "pitch_mm": tray.PITCH, "module_mm": tray.MODULE,
                "connector": "sliding dovetail", "checked_against": printer["printerId"],
                "pairs_checked": len(built) ** 2 * 2,
                "print": "flat on the underside, no supports; 3 perimeters, 20% infill, PLA or PETG",
                "hinge_pin": "3 mm rod or a length of 2.85 mm filament",
                "pieces": [s for s, _ in built]}
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(f"library ok: {len(built)} pieces, {manifest['pairs_checked']} matings checked, standard {tray.STANDARD}")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
