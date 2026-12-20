"""Rebuild Work App KR offline. Build only: fontTools and either Brotli or Node.js.

Reference build: Python 3.13, fontTools 4.63.0, Node.js 22.19.0.
Run python -X utf8 -B scripts/build-work-app-font.py from the checkout.
"""

import io
from pathlib import Path
import subprocess

from fontTools import subset
from fontTools.ttLib import TTFont, woff2

SKILLS = Path(__file__).resolve().parents[1] / "standalone-skills"
SOURCE = SKILLS / "html-report/assets/fonts"
TARGET = SKILLS / "work-app/assets/fonts"
LICENSE = "Pretendard-OFL.txt"
FAMILY = "Work App KR"


class NodeBrotli:
    """Use Node's built-in codec on build PCs without the Python Brotli module."""

    MODE_FONT = 2
    MODE_TEXT = 1

    @staticmethod
    def decompress(data):
        code = """
        const input = require('node:fs').readFileSync(0);
        process.stdout.write(require('node:zlib').brotliDecompressSync(input));
        """
        return subprocess.run(["node", "-e", code], input=data, stdout=subprocess.PIPE, check=True).stdout

    @staticmethod
    def compress(data, mode):
        code = """
        const zlib = require('node:zlib');
        const input = require('node:fs').readFileSync(0);
        const params = { [zlib.constants.BROTLI_PARAM_MODE]: Number(process.argv[1]) };
        process.stdout.write(zlib.brotliCompressSync(input, { params }));
        """
        return subprocess.run(["node", "-e", code, str(mode)], input=data, stdout=subprocess.PIPE, check=True).stdout


def main():
    if not woff2.haveBrotli:
        woff2.brotli = NodeBrotli
        woff2.haveBrotli = True

    # KS X 1001 rows 16–40 contain the 2,350 common precomposed Hangul syllables.
    syllables = {
        ord(bytes([row, col]).decode("euc_kr"))
        for row in range(0xB0, 0xC9) for col in range(0xA1, 0xFF)
    }
    required = syllables | set(range(32, 127))
    symbols = "₩℃℉€←↑→↓↔↕↗↘⇒⇧∑∆√∞≈≠≤≥■□▲△▼▽▶▷◀◁●○★☆※✓✗◆◇"
    extra = set(map(ord, symbols))
    for start, end in [(0xA0, 0xFF), (0x2000, 0x205F), (0x2460, 0x2473),
                       (0x3000, 0x301F), (0x3131, 0x3163), (0xFF01, 0xFF60)]:
        extra.update(range(start, end + 1))

    font = TTFont(SOURCE / "PretendardVariable.woff2", recalcTimestamp=False)
    if font["name"].getDebugName(1) != "Pretendard Variable":
        raise ValueError("Unexpected source font")
    options = subset.Options()
    options.name_IDs = ["*"]
    options.name_languages = ["*"]
    worker = subset.Subsetter(options=options)
    worker.populate(unicodes=required | extra)
    worker.subset(font)

    # Rename both the family and each variable instance's PostScript name.
    # Leave copyrights, trademark acknowledgements and designer credits intact.
    for entry in font["name"].names:
        if entry.nameID in (1, 3, 4, 6, 16, 25) or entry.nameID >= 256:
            name = entry.toUnicode().replace("Pretendard Variable", FAMILY)
            entry.string = name.replace("PretendardVariable", "WorkAppKR").encode(entry.getEncoding())
    license_text = (SOURCE / LICENSE).read_text(encoding="utf-8")
    font["name"].setName(license_text, 13, 3, 1, 0x409)

    output = io.BytesIO()
    font.save(output)
    data = output.getvalue()
    result = TTFont(io.BytesIO(data))
    if len(syllables) != 2350 or not required.issubset(result.getBestCmap()):
        raise ValueError("Incomplete Hangul or ASCII coverage")
    if result["name"].getDebugName(1) != FAMILY or result["name"].getDebugName(13) != license_text:
        raise ValueError("Missing subset family or license")
    if len(data) > 500_000:
        raise ValueError(f"Unexpected font size: {len(data)} bytes")
    TARGET.mkdir(parents=True, exist_ok=True)
    (TARGET / "WorkAppKR.woff2").write_bytes(data)
    (TARGET / LICENSE).write_bytes((SOURCE / LICENSE).read_bytes())
    print(f"{FAMILY}: {len(result.getBestCmap())} characters, {len(data)} bytes")


if __name__ == "__main__":
    main()
