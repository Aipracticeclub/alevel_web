"""Fill the 17 missing P1 answer layouts for 9608_w15_12 from its mark scheme."""
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "dist" / "index.html"
MS = ROOT / "pastpapers" / "9608" / "2015" / "9608_w15_ms_12.pdf"
PAPER_ID = "9608_w15_12"

spec = importlib.util.spec_from_file_location("p2answers", ROOT / "tools" / "build_p2_answers.py")
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
b.OUT_DIR = ROOT / "assets" / "practice-answers"


def load_portable():
    html = INDEX.read_text(encoding="utf8")
    marker = "window.__PORTABLE_DATA__="
    start = html.index(marker) + len(marker)
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(html)):
        c = html[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return html, start, i + 1, json.loads(html[start:i + 1])
    raise RuntimeError("embedded data not found")


def main():
    write = "--write" in sys.argv
    html, start, end, data = load_portable()
    rows = [q for q in data["data/practice-questions.json"] if q.get("paperId") == PAPER_ID]
    layouts = data["data/practice-answer-layouts.json"]
    print("rows:", len(rows), "existing layouts:", sum(1 for q in rows if layouts.get(q["id"], {}).get("regions")))
    import pdfplumber

    with pdfplumber.open(MS) as pdf:
        pages = pdf.pages
        words = {i: b.words_on_page(page) for i, page in enumerate(pages, 1)}
        combined = b.combined_labels(words)
        number_words = b.question_number_words(words, wide=False)
        record = {"markSchemeHeadingPages": {"1": [2], "2": [2]}}
        starts = b.find_question_starts(pages, words, record, max((q["number"] for q in rows), default=0), combined, number_words)
        print("starts:", sorted(starts.items()))
        ordered = sorted(starts.items())
        cache = {}
        result = {}
        for idx, (number, pos) in enumerate(ordered):
            q_start = (pos[0], pos[1] - 3)
            if idx + 1 < len(ordered):
                npos = ordered[idx + 1][1]
                q_end = (npos[0], npos[1] - 3)
            else:
                q_end = (len(pages), b.BODY_BOTTOM)
            labels = b.find_labels(words, pos, q_end)
            for row in [r for r in rows if r["number"] == number]:
                rid = row["id"]
                if layouts.get(rid, {}).get("regions"):
                    result[rid] = layouts[rid]
                    continue
                if row.get("part") and labels:
                    letter = row["part"]
                    label = next((l for l in labels if l[3] == letter), None)
                    if label:
                        nxt = next((l for l in labels if (l[0], l[1]) > (label[0], label[1])), None)
                        stop = (nxt[0], nxt[1] - 3) if nxt else q_end
                        regions = b.span_regions(pages, ((label[0], label[1] - 3), stop), rid, cache, set())
                    else:
                        regions = b.span_regions(pages, (q_start, q_end), rid, cache, set())
                else:
                    regions = b.span_regions(pages, (q_start, q_end), rid, cache, set())
                if regions:
                    result[rid] = {"status": "available", "regions": regions}
                print(" ", rid, "regions", len(regions or []))
    missing = [r["id"] for r in rows if r["id"] not in result]
    print("result:", len(result), "missing:", missing)
    if not write:
        (ROOT / "tools" / "_preview-p1-answers.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf8")
        return
    layouts.update(result)
    new_html = html[:start] + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + html[end:]
    backup = ROOT / "tools" / "_index.backup.html"
    if not backup.exists():
        shutil.copyfile(INDEX, backup)
    INDEX.write_text(new_html, encoding="utf8")
    print("wrote", INDEX)


if __name__ == "__main__":
    main()
