"""Fail when pip installed an older release than the latest on PyPI.

The weekly compat job installs several frameworks together. If their dependency pins clash, pip
quietly backtracks one of them to an old release (once google-adk 1.1.1 instead of 2.15.1), and
the job then tests the wrong version. Usage, after `pip install --upgrade ...`:
    python tools/check_latest.py langgraph google-adk ...
Prints a markdown note and exits 1 if anything is behind. A PyPI lookup that fails only warns,
so a network hiccup doesn't open a false issue.
"""
import importlib.metadata
import json
import re
import sys
import urllib.error
import urllib.request

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def latest_on_pypi(pkg):
    """Newest non-yanked release PyPI reports for pkg (info.version skips pre-releases)."""
    with urllib.request.urlopen(f"https://pypi.org/pypi/{pkg}/json", timeout=20) as r:
        return json.load(r)["info"]["version"]


def main(pkgs):
    behind, warnings = [], []
    for pkg in pkgs:
        if not NAME.match(pkg):
            warnings.append(f"skipped {pkg!r}: not a package name")
            continue
        try:
            installed = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            behind.append(f"- `{pkg}`: not installed at all")
            continue
        try:
            latest = latest_on_pypi(pkg)
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
            warnings.append(f"could not look up {pkg} on PyPI ({type(e).__name__}); not checked")
            continue
        if installed != latest:
            behind.append(f"- `{pkg}`: pip installed {installed}, latest is {latest}")

    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    if behind:
        print("### pip did not install the latest release\n")
        print("\n".join(behind))
        print("\nUsually two frameworks in this job pin a shared dependency to ranges that don't "
              "overlap, so pip fell back to an older release. `pip check` output and the install "
              "log show which dependency clashed; moving one framework to its own matrix group fixes it.")
        return 1
    print("all installed releases are the latest: " + " ".join(pkgs))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
