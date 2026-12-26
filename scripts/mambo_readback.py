"""Compare local speech to the pronunciation script using the bundled Whisper runtime."""
import json
import os
from pathlib import Path
import re
import sys
import unicodedata


def normalize(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    # Keep 1.6 distinct from 16. Whole numbers such as 20 may be read as 二十,
    # so avoid inferring a reading for longer strings of digits.
    digits = str.maketrans("0123456789", "零一二三四五六七八九")
    text = re.sub(r"(?<![0-9.])([0-9])\.([0-9]+)(?![0-9.])",
                  lambda m: (m[1] + "点" + m[2]).translate(digits), text)
    text = re.sub(r"(?<=\d)\.(?=\d)", "点", text)
    return re.sub(r"[\W_]+", "", text)


def readback(out, model_path):
    from faster_whisper import WhisperModel
    model = WhisperModel(str(model_path), device="cpu", compute_type="int8",
                         cpu_threads=min(6, os.cpu_count() or 1), local_files_only=True)
    manifest = json.loads((out / "voice.json").read_text("utf8"))
    results = []
    for row in manifest["lines"]:
        path = (out / row["src"]).resolve()
        path.relative_to(out.resolve())
        parts, _ = model.transcribe(str(path), language="zh", beam_size=4, temperature=0,
                                    condition_on_previous_text=False)
        heard = "".join(segment.text for segment in parts).strip()
        expected = row["spoken"]
        results.append({"id": row["id"], "expected": expected, "heard": heard,
                        "match": normalize(heard) == normalize(expected)})
    with (out / "readback.json").open("x", encoding="utf8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    different = [r["id"] for r in results if not r["match"]]
    print("建议回听 " + "、".join(different) if different else "回读与发音稿一致。", flush=True)


if __name__ == "__main__":
    readback(Path(sys.argv[1]), Path(sys.argv[2]))
