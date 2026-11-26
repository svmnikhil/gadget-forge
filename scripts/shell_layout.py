"""Pack a forge design into candidate shell layouts: python scripts/shell_layout.py <design.json> <out> [--leave-out U1,BB1]

design.json holds parts, boardId and breadboardId (phase-5/design.json). Writes <out>/packings.json
{packings, refused} and one massing PNG per packing. A part that cannot be packed (no size, mount or
access, or not in the catalogue) is left out of the packings and printed by its ref.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forge import shell_layout, tray  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pack a forge design into two or three shell layouts.")
    ap.add_argument("design", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--leave-out", default="", help="comma-separated refs not to pack, for example U1,BB1")
    ap.add_argument("--clearance", type=float, default=2.0, help="clearance between parts, mm")
    args = ap.parse_args(argv)

    design = json.loads(args.design.read_text())
    catalogue = tray.bench_parts()
    board = catalogue.get(design.get("boardId", "board-nano"))
    breadboard = catalogue.get(design.get("breadboardId", "bb-830"))
    leave_out = [r.strip() for r in args.leave_out.split(",") if r.strip()]
    parts = design.get("parts") or []

    refused = shell_layout.design_refusals(parts, board, breadboard, catalogue, leave_out)
    for r in refused:
        print(f"refused {r['ref']}: {r['reason']}")
    packings = shell_layout.pack_design(parts, board, breadboard, catalogue,
                                        leave_out=leave_out + [r["ref"] for r in refused],
                                        clearance_mm=args.clearance)

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "packings.json").write_text(json.dumps({"packings": packings, "refused": refused}, indent=1) + "\n")
    for packing in packings:
        shell_layout.render(packing, args.out / f"{packing['name']}.png")
    print(f"wrote {len(packings)} packings and pictures to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
