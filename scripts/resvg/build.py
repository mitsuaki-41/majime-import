"""Build the Linux Node addon and its license and source bundle."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tarfile
from urllib.request import urlopen


HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "build/resvg"
SRC = OUT / "source"
CRATE = SRC / "resvg-js"
TARGET = "x86_64-unknown-linux-gnu"
BINDING = "resvgjs.linux-x64-gnu.node"
SOURCES = {
    "thx/resvg-js": ("9ca058462ac529120c8cc84ddcd6fef644cc5406",
                     "7ce8697451237577d473361aa688917a48cba00c4a8f3302a833455c9c2013fa"),
    "zimond/resvg": ("3495d8705b302d6d266748516973606ca9657906",
                     "08d15a07f930ee4dfb7971b792697c32059b25a5c10aa283ee672488a2417713"),
}
# Only used at link time to retain the Node binary's glibc 2.28 baseline.
GLIBC = {
    "libc6": "0ee0f0bfcd7b59ffda1dbc76ef58fa79512913204f2a336206467bfbf45bc69f",
    "libc6-dev": "76b8413920d91a9a4289f99839933d0d30095e0ec12b05bb4f1a7f27e5ef4a55",
}


def download(url, digest):
    path = OUT / "cache" / url.rsplit("/", 1)[1]
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        data = path.read_bytes()
    else:
        with urlopen(url, timeout=90) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Checksum mismatch for {path}")
    if not path.exists():
        path.write_bytes(data)
    return path


def write(path, data):
    if not path.exists() or path.read_bytes() != data:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def sources():
    # Keep the MPL sources and workspace manifests, excluding test images and fonts.
    files = {}
    for repo, (rev, digest) in SOURCES.items():
        archive = download(f"https://codeload.github.com/{repo}/tar.gz/{rev}", digest)
        name = repo.split("/")[1]
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar:
                if not member.isfile():
                    continue
                rel = Path(member.name).relative_to(f"{name}-{rev}")
                if ".." in rel.parts or "tests" in rel.parts:
                    continue
                if rel.name in ("Cargo.toml", "LICENSE", "LICENSE.txt") or rel.suffix == ".rs":
                    files[SRC / name / rel] = tar.extractfile(member).read()
    for name in ("Cargo.toml", "Cargo.lock", "about.toml"):
        files[CRATE / name] = (HERE / name).read_bytes()
    for path, data in files.items():
        write(path, data)
    extra = [p for p in SRC.rglob("*") if p.is_file() and p not in files]
    if extra:
        raise ValueError(f"Unexpected files in build/resvg/source: {extra}")
    with tarfile.open(OUT / "resvg-source.tar.xz", "w:xz") as tar:
        for path in sorted(files):
            info = tarfile.TarInfo(path.relative_to(SRC).as_posix())
            info.size = len(files[path])
            with path.open("rb") as f:
                tar.addfile(info, f)


def sysroot():
    root = OUT / "glibc-2.28"
    for name, sha in GLIBC.items():
        url = f"https://archive.debian.org/debian/pool/main/g/glibc/{name}_2.28-10+deb10u1_amd64.deb"
        subprocess.run(["dpkg-deb", "-x", download(url, sha), root], check=True)
    # Debian's absolute development symlinks would otherwise use the host libc.
    for link in (root / "usr/lib/x86_64-linux-gnu").glob("*.so"):
        if link.is_symlink() and link.readlink().is_absolute():
            dest = root / link.readlink().relative_to("/")
            if dest.is_file():
                link.unlink()
                link.symlink_to(os.path.relpath(dest, link.parent))
    return root


def cargo(*args):
    return subprocess.check_output(["cargo", *args], cwd=CRATE, text=True)


def compile_addon():
    root = sysroot()
    cargo("fetch", "--locked")
    cargo("rustc", "--release", "--frozen", "--target-dir", OUT / "target", "--",
          f"-Lnative={root}/usr/lib/x86_64-linux-gnu", f"-Lnative={root}/lib/x86_64-linux-gnu",
          f"-Clink-arg=--sysroot={root}")
    lib = OUT / "target/release/libresvg_js.so"
    versions = subprocess.check_output(["readelf", "-V", lib], text=True)
    if any(int(n) > 28 for n in re.findall(r"GLIBC_2\.(\d+)", versions)):
        raise ValueError("Addon requires glibc newer than 2.28")
    shutil.copyfile(lib, OUT / BINDING)
    rust = subprocess.check_output(["rustc", "--print", "sysroot"], text=True).strip()
    shutil.copyfile(Path(rust) / "share/doc/rust/COPYRIGHT-library.html", OUT / "COPYRIGHT-library.html")


def tree(edges):
    data = cargo("tree", "--frozen", "--target", TARGET, "--edges", edges, "--prefix", "none")
    return {" ".join(line.split()[:2]) for line in data.splitlines()}


def generate_notices():
    # cargo-about reports the project, normal dependencies and build tools.
    report = json.loads(cargo("about", "generate", "--frozen", "--fail", "--format", "json"))
    packages = tree("normal,build")
    normal = tree("normal,no-proc-macro")
    groups = {}
    seen = set()
    for entry in report["licenses"]:
        names = set()
        for use in entry["used_by"]:
            crate = use["crate"]
            names.add(f"{crate['name']} v{crate['version']}")
        text = entry["text"]
        if not entry["source_path"] and entry["id"] != "Apache-2.0":
            # Offline cargo-about uses generic SPDX text for these packages.
            # The napi crates share the upstream repository's MIT file.
            if all(n.split()[0] in ("napi", "napi-sys", "napi-derive", "napi-derive-backend",
                                    "napi-build") for n in names):
                text = (HERE / "napi-LICENSE").read_text()
            elif names == {"adler32 v1.2.0"}:
                manifest = entry["used_by"][0]["crate"]["manifest_path"]
                text = (Path(manifest).parent / "LICENSE").read_text()
            else:
                raise ValueError(f"Check missing attribution for {sorted(names)}")
        clean = "\n".join(line.rstrip() for line in text.strip("\n\r").splitlines())
        if not clean or "<copyright holders>" in clean:
            raise ValueError(f"Incomplete license for {sorted(names)}")
        groups.setdefault((entry["id"], clean), set()).update(names)
        seen.update(names)
    if seen != packages:
        raise ValueError(f"cargo-about differs from cargo tree: {sorted(seen ^ packages)}")

    sections = [
        "majime-import — Linux x86_64 resvg-js addon\n"
        "Generated from Cargo.lock with cargo-about. The package list includes the root crate.\n"
        "Build dependencies and procedural macros are listed separately. Inclusion in the\n"
        "graph does not imply that all code survives linking. See runtime/resvg-source.tar.xz\n"
        "for the MPL-2.0 sources, the Linux manifest, Cargo.lock and about.toml.",
        "\n".join(f"https://github.com/{repo}/tree/{rev}" for repo, (rev, _) in SOURCES.items()),
        "Normal dependency graph\n" + "\n".join(sorted(normal)),
        "Build tools and procedural macros only\n" + "\n".join(sorted(packages - normal)),
    ]
    for (spdx, text), names in sorted(groups.items()):
        sections.append(spdx + "\n" + "\n".join(sorted(names)) + "\n\n" + text)
    for item in sorted(report["crates"], key=lambda item: item["package"]["name"]):
        crate = item["package"]
        for name in ("COPYRIGHT", "COPYING", "NOTICE", "AUTHORS"):
            path = Path(crate["manifest_path"]).parent / name
            if path.is_file():
                sections.append(f"{crate['name']} v{crate['version']} — {name}\n\n" +
                                "\n".join(s.rstrip() for s in path.read_text().strip().splitlines()))
    text = ("\n\n" + "-" * 72 + "\n\n").join(sections) + "\n"
    write(OUT / "resvg-notices.txt", text.encode())
    print(f"cargo-about covered {len(packages)} packages including {len(packages - normal)} build-only")


if __name__ == "__main__":
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("Build the importer on Linux x86_64")
    sources()
    compile_addon()
    generate_notices()
    # The upstream JS loader checks for a sibling addon before trying npm.
    module = HERE.parents[1] / "lib/node_modules/@resvg/resvg-js"
    if (module / "js-binding.js").is_file():
        shutil.copyfile(OUT / BINDING, module / BINDING)
