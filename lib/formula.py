"""Rasterize explicit Anki math spans for the PSP's theme-colored T8 renderer."""
import base64
import json
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys

# Leave single dollar signs alone: prices are common on vocabulary cards.
MATH = re.compile(
    r"\\\((.*?)\\\)|\\\[(.*?)\\\]|\$\$(.*?)\$\$|"
    r"\[latex\](.*?)\[/latex\]|\[\$\](.*?)\[/\$\]|\[\$\$\](.*?)\[/\$\$\]",
    re.DOTALL | re.IGNORECASE,
)


def protect_inequalities(html):
    # A raw x<y in a TSV field can consume the rest of the face as an HTML
    # tag. Preserve actual Anki formatting tags inside math spans.
    return MATH.sub(lambda m: re.sub(r"<(?=[a-zA-Z])(?!(?:br|span|div|b|i|u|font|strong|em)\b[^<>]*>)",
                                     "&lt;", m[0], flags=re.I), html)


class Formulas:
    def __init__(self):
        self.worker = None
        self.cache = {}
        self.errors = 0

    def close(self):
        if self.worker:
            self.worker.stdin.close()
            self.worker.stdout.close()
            self.worker.wait()
            self.worker = None
        if self.errors:
            print(f"Warning: {self.errors} unsupported formula(s) kept as text", file=sys.stderr)

    def render(self, text, importer):
        def replace(match):
            source = next(g for g in match.groups() if g is not None).strip()
            if not source:
                return match[0]
            if source not in self.cache:
                result = self.convert(source)
                if "error" in result:
                    self.errors += 1
                    if self.errors <= 5:
                        print(f"Warning: card {importer.card_id}: {result['error']}", file=sys.stderr)
                    self.cache[source] = None
                else:
                    w, h = result["width"], result["height"]
                    pixels = base64.b64decode(result["alpha"], validate=True)
                    if not (1 <= w <= 428 and 1 <= h <= 148 and len(pixels) == w * h):
                        raise ValueError("invalid MathJax bitmap dimensions")
                    mid = importer.add_media(None, "math8", pixels)
                    self.cache[source] = f"\n\x1e{mid}:{w}:{h}\n"
            return self.cache[source] or match[0]

        return MATH.sub(replace, text)

    def convert(self, source):
        if len(source) > 4096:
            return {"error": "formula longer than 4096 characters"}
        if not self.worker:
            directory = Path(__file__).resolve().parent
            bundled = directory / "runtime" / "node"
            node = bundled if bundled.is_file() else shutil.which("node")
            if not node:
                raise ValueError("math needs Node.js and npm ci --prefix lib")
            try:
                self.worker = subprocess.Popen(
                    [node, "--max-old-space-size=256", directory / "mathjax.cjs"],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")
            except PermissionError as exc:
                raise ValueError(f"Cannot execute {node}. Check executable permissions") from exc
            except OSError as exc:
                raise ValueError(f"Cannot start {node}: {exc}") from exc
        self.worker.stdin.write(json.dumps(source) + "\n")
        self.worker.stdin.flush()
        if not select.select([self.worker.stdout], [], [], 10)[0]:
            self.worker.kill()
            self.worker.wait()
            self.worker.stdin.close()
            self.worker.stdout.close()
            self.worker = None
            return {"error": "MathJax timed out"}
        line = self.worker.stdout.readline()
        if not line:
            raise ValueError("MathJax exited unexpectedly. Check the installation (README.md)")
        return json.loads(line)
