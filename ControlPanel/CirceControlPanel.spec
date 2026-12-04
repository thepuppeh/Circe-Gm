# -*- mode: python ; coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
from pathlib import Path
from PyInstaller.utils.hooks.tcl_tk import tcltk_info

if not tcltk_info.available:
    raise SystemExit("The build Python cannot load Tcl/Tk. Install or repair Python with Tcl/Tk support.")

panel = Path(SPECPATH)
spec = Analysis(
    [str(panel / "circe_panel.pyw")],
    pathex=[str(panel), str(panel.parent / "Python")],
    datas=[(str(panel / "assets" / "circe.png"), "assets"),
           (str(panel / "panel_bridge_host.py"), ".")],
    excludes=["lancedb", "numpy", "pyarrow", "PIL", "pymupdf", "fitz"],
)
# Let supported Windows provide its system DLLs. Install the Microsoft
# x64 Visual C++ Redistributable separately if its runtime is missing.
windows_runtime = ("api-ms-win-", "ucrtbase.dll", "vcruntime140", "msvcp140")
binaries = [
    entry for entry in spec.binaries
    if not Path(entry[0]).name.lower().startswith(windows_runtime)
]
pyz = PYZ(spec.pure)
exe = EXE(
    pyz, spec.scripts, binaries, spec.datas, [],
    name="Circe Control Panel",
    console=False,
    upx=False,
    icon=str(panel / "assets" / "circe.ico"),
)
