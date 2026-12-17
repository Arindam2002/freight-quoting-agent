"""Bundle the diagram JSON files into one page that renders them with Excalidraw.

    python3 docs/diagrams/build.py   ->   docs/diagrams/index.html (open it in a browser)

Each NN-name.json is a list of Excalidraw "skeleton" elements (shapes may carry a `label`);
the page turns them into full elements with convertToExcalidrawElements. The JSON is pasted
into the page so it opens straight from disk.
"""

import json
from pathlib import Path

HERE = Path(__file__).parent
diagrams = [{"name": p.stem, "elements": json.loads(p.read_text())}
            for p in sorted(HERE.glob("[0-9][0-9]-*.json"))]
page = (HERE / "viewer.html").read_text().replace(
    "/*DIAGRAMS*/[]", json.dumps(diagrams).replace("</", "<\\/"))
(HERE / "index.html").write_text(page)
print(f"{len(diagrams)} diagrams -> {HERE / 'index.html'}")
