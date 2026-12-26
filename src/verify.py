"""Can I still trust the published figures after a change? From the repository root: python src/verify.py

I rebuild everything in a temporary copy and compare it with what is in this folder, so nothing here is changed.
I stop at the first failure. A pass means the code and the saved results agree with each other. It does not mean
the NHS returns are right, or that every sentence in the article is.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import nbformat
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def stop(message):
    sys.exit(f"STOP  {message}")


def run(args, cwd):
    """Run a command in the copy. If it fails, I show the end of its error and stop."""
    done = subprocess.run([sys.executable, *args], cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        stop(f"{' '.join(args)}\n{done.stderr[-1500:]}")
    return done.stdout


def cells(path):
    return [(cell.cell_type, cell.source) for cell in nbformat.read(path, as_version=4).cells]


def read(path):
    return pd.read_csv(path) if path.suffix == ".csv" else pd.read_parquet(path)


def tables(root):
    gold = root / "data" / "gold"
    return {p.name: p for p in gold.iterdir() if p.suffix in {".csv", ".parquet"}}


with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp)
    for folder in ("src", "notebooks", "data"):
        shutil.copytree(ROOT / folder, copy / folder, ignore=shutil.ignore_patterns("silver", "gold", "__pycache__", ".ipynb_checkpoints"))

    # 1. The notebooks in this folder are the ones build_notebooks.py writes.
    shutil.rmtree(copy / "notebooks")
    run(["src/build_notebooks.py"], copy)
    built = sorted((copy / "notebooks").glob("*.ipynb"))
    saved = sorted((ROOT / "notebooks").glob("*.ipynb"))
    if [p.name for p in built] != [p.name for p in saved]:
        stop("the notebooks folder and build_notebooks.py do not list the same notebooks")
    for mine, theirs in zip(saved, built):
        if cells(mine) != cells(theirs):
            stop(f"{mine.name} differs from build_notebooks.py: I edited one and not the other")
    print("PASS  notebooks match build_notebooks.py")

    # 2. Every notebook runs in order, so every assertion inside them holds. Silver and gold start empty.
    for notebook in built:
        run(["-m", "nbconvert", "--to", "notebook", "--execute", "--inplace", f"notebooks/{notebook.name}"], copy)
        print(f"PASS  {notebook.name}")

    # 3. The gold tables in this folder are the ones the code produces. I compare values, not bytes:
    #    a different pandas version writes different bytes for the same table.
    old, new = tables(ROOT), tables(copy)
    if set(old) != set(new):
        stop(f"gold tables in only one place: {sorted(set(old) ^ set(new))}")
    for name in sorted(old):
        try:
            pd.testing.assert_frame_equal(read(old[name]), read(new[name]), check_dtype=False, rtol=1e-9, atol=1e-12)
        except AssertionError as error:
            stop(f"data/gold/{name} is not what the code produces\n{error}")
    print(f"PASS  {len(old)} gold tables match a fresh rebuild")

    # 4. The suspect-zero test behind the README's correction still gives the saved output.
    if run(["src/check_flu_zeros.py"], copy) != (ROOT / "data" / "revisions" / "flu-zeros-output.txt").read_text():
        stop("check_flu_zeros.py no longer gives data/revisions/flu-zeros-output.txt")
    print("PASS  suspect-zero output matches the saved copy")

print("\nAll checks passed. Not checked: charts, figures typed into the README, and whether the NHS returns are right.")
