"""Package majime-import with its offline Linux math runtime."""
import hashlib
import json
from pathlib import Path
import shutil
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile


VERSION = Path("VERSION").read_text().strip()


# Official node-v24.24.0-linux-x64 archive, without npm or the developer tools.
NODE_FILES = {
    "bin/node": "33a44002e9325102d5c6b62ded489d780fa5de598991538bc3c83187718ce48f",
    "LICENSE": "0d3371e921ea91519c5fb046f169eb2fb3ac3a9cee53d06a7e87604425dc491b",
}


def math_runtime():
    node = shutil.which("node")
    error = "Put the official node-v24.24.0-linux-x64/bin first on PATH (docs/development.md)"
    if not node:
        raise ValueError(error)
    root = Path(node).resolve().parent.parent
    for name, expected in NODE_FILES.items():
        path = root / name
        if not path.is_file():
            raise ValueError(error)
        digest = hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(block)
        if digest.hexdigest() != expected:
            raise ValueError(error)
        yield path, "lib/runtime/" + path.name

    # Include compiled JavaScript and the GNU/Linux x64 binding only.
    modules = {
        "@mathjax/src": ("LICENSE", "cjs/package.json", "cjs/**/*.js", "components/cjs/source.cjs"),
        "@mathjax/mathjax-stix2-font": ("cjs/package.json", "cjs/common.js", "cjs/svg.js",
                                       "cjs/svg/**/*.js"),
        "mhchemparser": ("LICENSE.txt", "dist/mhchemParser.js"),
        "@resvg/resvg-js": ("LICENSE", "index.js", "js-binding.js"),
    }
    lock = json.loads(Path("lib/package-lock.json").read_text())["packages"]
    if lock["node_modules/@resvg/resvg-js"]["version"] != "2.6.2":
        raise ValueError("Update the pinned Rust sources together with the JS wrapper")
    binding = "resvgjs.linux-x64-gnu.node"
    yield Path("build/resvg") / binding, "lib/node_modules/@resvg/resvg-js/" + binding
    for name, patterns in modules.items():
        key = "node_modules/" + name
        directory = Path("lib") / key
        manifest = directory / "package.json"
        if not manifest.is_file() or json.loads(manifest.read_text())["version"] != lock[key]["version"]:
            raise ValueError(f"Missing or outdated {name}. Run npm ci --prefix lib --ignore-scripts --omit=optional")
        for pattern in ("package.json", *patterns):
            paths = sorted(directory.glob(pattern))
            if not paths:
                raise ValueError(f"Missing {name}/{pattern}")
            for path in paths:
                yield path, path.as_posix()


def package_importer():
    runtime = list(math_runtime())
    target = Path(f"build/majime-import-v{VERSION}.zip")
    root = "majime-import/"
    with ZipFile(target, "w", ZIP_DEFLATED) as archive:
        for name in ("README.md", "CHANGELOG.md", "LICENSE", "THIRD_PARTY_NOTICES.md",
                     "VERSION", "majime-import", "requirements.txt"):
            archive.write(name, root + name)
        archive.write("build/resvg/COPYRIGHT-library.html", root + "lib/runtime/COPYRIGHT-library.html")
        archive.write("build/resvg/resvg-notices.txt", root + "lib/resvg-notices.txt")
        archive.write("build/resvg/resvg-source.tar.xz", root + "lib/runtime/resvg-source.tar.xz", ZIP_STORED)
        archive.write("lib/Unicode-LICENSE", root + "lib/runtime/Unicode-LICENSE")
        for path, name in runtime:
            # SVG imports the default font even with an explicit fontData option.
            if name == "lib/node_modules/@mathjax/src/cjs/package.json":
                config = json.loads(path.read_text())
                if config["imports"]["#default-font/*"] != "@mathjax/mathjax-newcm-font/cjs/*":
                    raise ValueError("Check the MathJax default font mapping")
                config["imports"]["#default-font/*"] = "@mathjax/mathjax-stix2-font/cjs/*"
                config["majime-import"] = "Modified the default font mapping to use STIX2."
                archive.writestr(root + name, json.dumps(config, indent=2) + "\n")
            else:
                archive.write(path, root + name)
        for name in ("__init__.py", "apkg.py", "animation.py", "history.py", "schema.sql",
                     "formula.py", "mathjax.cjs", "STIX-OFL.txt", "package.json", "package-lock.json"):
            archive.write(Path("lib") / name, root + "lib/" + name)
        # Only ship the examples, even when users keep their own decks here.
        for name in ("words.csv", "Science2026.tsv", "Science2026.md"):
            archive.write(Path("input") / name, root + "input/" + name)
        archive.writestr(root + "output/", b"")
    print(target)


if __name__ == "__main__":
    package_importer()
