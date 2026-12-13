"""Render the measured held-out rows from this run for the portfolio recording."""

import json
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from tempfile import TemporaryDirectory

results = Path(__file__).parent / "results"
data = json.loads((results / "benchmark.json").read_text())
image = Image.new("RGB", (1360, 600), "#122128")
draw = ImageDraw.Draw(image)
font = ImageFont.load_default(size=25)
draw.text(
    (40, 32),
    "Held-out retrieval results",
    font=ImageFont.load_default(size=40),
    fill="white",
)
draw.text(
    (40, 104),
    f"Commit {data['commit'][:12]}   ·   {data['embedding']}",
    font=font,
    fill="#b9d7db",
)
columns = [40, 245, 355, 525, 695, 940, 1150]
for i, label in enumerate(
    ["Mode", "N", "Hit @ 5", "MRR", "All sources @ 5", "Abstentions*", "p95 (ms)"]
):
    draw.text((columns[i], 196), label, font=font, fill="#74e6c4")
for i, row in enumerate(r for r in data["metrics"] if r["split"] == "test"):
    values = [
        row["mode"],
        str(row["n"]),
        f"{row['hit_at_5']:.2f}",
        f"{row['mrr']:.2f}",
        f"{row['all_sources_at_5']:.2f}",
        f"{row['correct_abstentions']}/{row['unanswerable']}",
        f"{row['p95_ms']:.0f}",
    ]
    for x, v in zip(columns, values):
        draw.text((x, 255 + 54 * i), v, font=font, fill="white")
draw.text(
    (40, 520),
    "*Correct abstentions on held-out unanswerable questions.",
    font=font,
    fill="#b9d7db",
)
with TemporaryDirectory() as temp:
    frame = Path(temp) / "results.png"
    image.save(frame)
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-loop",
            "1",
            "-i",
            str(frame),
            "-t",
            "7",
            "-c:v",
            "libvpx-vp9",
            "-pix_fmt",
            "yuv420p",
            str(results / "held-out-results.webm"),
        ],
        check=True,
    )
