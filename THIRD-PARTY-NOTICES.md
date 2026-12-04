# Third-party notices

These notices document the components used by Circe GM. Each component remains under its own terms. Circe's own code is licensed under [AGPL-3.0-only](LICENSE).

## Pathfinder and Foundry

Pathfinder is a trademark of Paizo Inc. Circe GM is an independent, unofficial project. The bundled settlement examples are original. Compatibility references describe the Pathfinder 2e system used in Foundry.

The Circe Foundry module calls the installed PF2e system's APIs and looks up items in its compendiums. The PF2e system software is under Apache-2.0. Paizo content in that system has separate terms. Foundry VTT, the compendiums, rulebook PDFs, and Foundry-provided icon fonts are separate from Circe's source and desktop executable. Rights to use them come from their respective providers. [PF2e software licence](https://github.com/foundryvtt/pf2e/blob/master/LICENSE) · [Foundry VTT agreement](https://foundryvtt.com/article/license/) · [Font Awesome licence](https://fontawesome.com/license/free)

The documentation screenshots show Circe running in Foundry VTT with the installed Pathfinder 2e system. The native item icons in the merchant screenshot belong to their respective rights holders.

## User-installed bridge and service dependencies

| Component | Use and terms |
| --- | --- |
| CPython, Tcl/Tk and SQLite | Python and Tcl/Tk run the source launchers. The bridge uses Python's SQLite extension. [Python notices](https://docs.python.org/3/license.html) · [Tcl/Tk licence](https://www.tcl.tk/software/tcltk/license.html) · [SQLite public domain dedication](https://www.sqlite.org/copyright.html) |
| PyMuPDF and MuPDF | Optional in-process PDF search. Artifex distributes PyMuPDF under AGPLv3 or a commercial licence. The user installs it into the bridge environment. Any distribution combining it with the bridge needs separate licence review. [Artifex licensing](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) |
| LanceDB, Apache Arrow/PyArrow and NumPy | Optional semantic search in the bridge. Apache-2.0 for LanceDB and Arrow, BSD-3-Clause for NumPy. Their wheels can have additional native components and notices. [LanceDB licence](https://github.com/lancedb/lancedb/blob/main/LICENSE) · [Arrow licence and notice](https://github.com/apache/arrow/blob/main/LICENSE.txt) · [NumPy licence](https://github.com/numpy/numpy/blob/main/LICENSE.txt) |
| Ollama and ComfyUI | Separate processes used via their local HTTP APIs. Ollama code is MIT. ComfyUI code is GPLv3. Models, LoRAs and third-party nodes have their own terms. [Ollama licence](https://github.com/ollama/ollama/blob/main/LICENSE) · [ComfyUI licence](https://github.com/Comfy-Org/ComfyUI/blob/master/LICENSE) |
| Obsidian | Optional separate application for reading Markdown exports. Its own terms apply. [Obsidian terms](https://obsidian.md/terms) |
| Qwen3 8B and EmbeddingGemma | Separately acquired Ollama models. The upstream Qwen3-8B release is Apache-2.0. EmbeddingGemma uses Google's Gemma Terms and prohibited use policy. Verify the terms of the exact model and any derivatives before redistribution or hosting. [Qwen3-8B model card](https://huggingface.co/Qwen/Qwen3-8B) · [EmbeddingGemma model card](https://huggingface.co/google/embeddinggemma-300m) · [Gemma Terms](https://ai.google.dev/gemma/terms) |
| Custom narration and artwork models | The local `circe-rp` alias, Rocinante and FormatC benchmark imports, artwork checkpoints, reference images and LoRAs are outside the shipped scope. Their exact files and parent-model permissions need review before any weights or reference images are offered for download. |

The audited Windows bridge environment resolved LanceDB 0.41.0 with these additional Python dependencies. This records the observed environment. Future releases that bundle wheels must collect their exact licence and notice files, including native dependencies inside the wheels.

| Licence or terms in the installed distribution | Additional packages |
| --- | --- |
| Apache-2.0 | deprecation 2.1.0, overrides 7.7.0, lance-namespace 0.13.0, lance-namespace-urllib3-client 0.13.0, tzdata 2026.6 |
| Apache-2.0 or BSD-2-Clause | packaging 26.4 |
| Apache-2.0 and BSD-family notices | python-dateutil 3.0.0 |
| MIT | pydantic 2.14.4, pydantic-core 2.50.5, annotated-types 0.8.0, typing-inspection 0.4.5, six 1.17.0, urllib3 2.8.0 |
| PSF-2.0 | typing-extensions 4.16.0 |
| MPL-2.0 and MIT | tqdm 4.70.1 |
| BSD-3-Clause | colorama 0.4.6 |

## Build tools, icons and roadmap

PyInstaller 6.22.3 builds the Windows panel. Its bootloader exception permits distribution of the packaged application under the application's applicable terms. That exception leaves other components' terms in force. Pillow 10.4.0 (HPND) is used by the icon generator. Node.js runs the JavaScript tests. The build and test environments are separate from the release. [PyInstaller licence and exception](https://pyinstaller.org/en/stable/license.html) · [Pillow licence](https://github.com/python-pillow/Pillow/blob/10.4.0/LICENSE) · [Node.js licence](https://github.com/nodejs/node/blob/main/LICENSE)

The audited Windows packaging environment used altgraph 0.17.5, pefile 2024.8.26, and setuptools 84.2.1 (MIT), packaging 26.4 (Apache-2.0 or BSD-2-Clause), pywin32-ctypes 0.2.3 (BSD-3-Clause), and pyinstaller-hooks-contrib 2026.10 (package metadata lists Apache-2.0 and GPLv2 terms). These are tooling dependencies. Recheck the archive and the terms of any hook code copied into a distributed artifact when changing the recipe. [PyInstaller hooks terms](https://github.com/pyinstaller/pyinstaller-hooks-contrib/blob/master/LICENSE)

The pink Circe PNG and ICO are produced by [Circe's drawing script](ControlPanel/make_icon.py). The illustrated roadmap is a Circe composition with Microsoft's Segoe UI and Cambria rendered into the image. No font files are included. [Microsoft font redistribution FAQ](https://learn.microsoft.com/en-us/typography/fonts/font-faq)

## Windows executable notice pack

The unsigned Windows x64 build uses Python 3.13.18 from Astral's Python Build Standalone distribution and OpenSSL 3.5.10. The [runtime provenance](docs/panel-runtime.json) records the source archive and binary SHA-256. Rebuilding with another runtime changes the bundled components and requires corresponding notices.

| Included component | Upstream notice |
| --- | --- |
| Python 3.13.18 | [CPython licence](docs/third-party/LICENSE.cpython.txt), [Windows distribution terms](docs/third-party/cpython-windows-distribution.txt) |
| OpenSSL 3.5.10 | [Apache-2.0 licence](docs/third-party/LICENSE.openssl-3.txt) |
| Tcl and Tk 8.6.15 | [Tcl](docs/third-party/LICENSE.tcl.txt), [Tk](docs/third-party/tk-8.6.15.txt) |
| SQLite 3.54.1 | [SQLite dedication](docs/third-party/LICENSE.sqlite.txt) |
| libmpdec 4.0.0 and Expat 2.9.0 | [libmpdec](docs/third-party/LICENSE.mpdecimal.txt), [Expat](docs/third-party/LICENSE.expat.txt) |
| bzip2, liblzma and libffi | [bzip2](docs/third-party/LICENSE.bzip2.txt), [liblzma](docs/third-party/LICENSE.liblzma.txt), [libffi](docs/third-party/LICENSE.libffi.txt) |
| zlib and zlib-ng | [zlib](docs/third-party/LICENSE.zlib.txt), [zlib-ng](docs/third-party/LICENSE.zlib-ng.txt) |
| Unicode data 15.1.0 | [Unicode data licence](docs/third-party/unicode-data.txt) |
| PyInstaller 6.22.3 | [Full terms and bootloader exception](docs/third-party/pyinstaller-6.22.3.txt) |

The Windows system DLLs and standalone Microsoft CRT DLLs are excluded by the build recipe. If Windows needs them, install the x64 Visual C++ Redistributable from Microsoft. The application licence applies to Circe's own code. The upstream Windows and Python notices apply to their respective components. [Microsoft supported downloads](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)

The package contains Circe source as corresponding application source, including the build recipe. PyMuPDF remains an optional AGPLv3 dependency for the separately configured bridge. It is absent from the bundled panel. Users supply their own PDFs, models, and Foundry installation.
