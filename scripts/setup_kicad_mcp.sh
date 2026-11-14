#!/bin/bash
# Installs the KiCad MCP server into vendor/ and checks it can see KiCad. Run from the repo root.
set -e
mkdir -p vendor && cd vendor
[ -d KiCAD-MCP-Server ] || git clone --depth 1 https://github.com/mixelpixx/KiCAD-MCP-Server.git
cd KiCAD-MCP-Server
npm install
npm run build
KPY="/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3"
if [ -x "$KPY" ]; then
  "$KPY" -m pip install -r requirements.txt || echo "WARNING: pip install into KiCad's Python failed"
  "$KPY" -c "import pcbnew; print('KiCad', pcbnew.GetBuildVersion())"
else
  echo "WARNING: KiCad's Python not found at $KPY. Is KiCad installed in /Applications?"
fi
./setup-macos.sh --verify || true
echo "Done. Server at: $(pwd)/dist/index.js (the runner finds it automatically)"
