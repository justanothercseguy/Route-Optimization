"""Download / prepare benchmark datasets into data/ (git-ignored).

    python -m bench.download_data solomon     # Solomon VRPTW (100 customers)
    python -m bench.download_data cvrplib     # CVRPLIB set X (+ .sol best-known files)

Check each dataset's licence/terms before use. If a download URL has moved,
download the archive manually from the page printed below and run:
    python -m bench.download_data solomon --archive path/to/file.zip
"""
from __future__ import annotations

import argparse
import io
import shutil
import tarfile
import urllib.request
import zipfile
from pathlib import Path

from bench.vrp_io import REPO_ROOT

DATA = REPO_ROOT / "data"

SOURCES = {
    "solomon": {
        "page": "https://www.sintef.no/projectweb/top/vrptw/solomon-benchmark/",
        "urls": ["https://www.sintef.no/globalassets/project/top/vrptw/solomon/solomon-100.zip"],
    },
    "cvrplib": {
        "page": "http://vrp.galgos.inf.puc-rio.br/index.php/en/",
        "urls": ["http://vrp.galgos.inf.puc-rio.br/media/com_vrp/instances/Vrp-Set-X.tgz"],
    },
}


def _extract(blob: bytes, dest: Path, suffixes: tuple[str, ...]) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    n = 0
    if blob[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for m in z.namelist():
                if m.lower().endswith(suffixes):
                    (dest / Path(m).name).write_bytes(z.read(m))
                    n += 1
    else:
        with tarfile.open(fileobj=io.BytesIO(blob)) as t:
            for m in t.getmembers():
                if m.isfile() and m.name.lower().endswith(suffixes):
                    (dest / Path(m.name).name).write_bytes(t.extractfile(m).read())
                    n += 1
    return n


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("dataset", choices=list(SOURCES))
    p.add_argument("--archive", help="use a manually downloaded archive instead")
    a = p.parse_args(argv)
    src = SOURCES[a.dataset]
    dest = DATA / a.dataset
    suffixes = (".txt",) if a.dataset == "solomon" else (".vrp", ".sol")
    if a.archive:
        n = _extract(Path(a.archive).read_bytes(), dest, suffixes)
        print(f"extracted {n} files to {dest}")
        return
    for url in src["urls"]:
        try:
            print(f"downloading {url} ...")
            with urllib.request.urlopen(url, timeout=60) as r:
                blob = r.read()
            n = _extract(blob, dest, suffixes)
            print(f"extracted {n} files to {dest}")
            return
        except Exception as e:  # noqa: BLE001 — report and fall through to manual instructions
            print(f"  failed: {e}")
    print(f"\nAutomatic download failed. Download the archive from\n  {src['page']}\n"
          f"then run: python -m bench.download_data {a.dataset} --archive <file>")


if __name__ == "__main__":
    main()
