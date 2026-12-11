"""Build per-question/part answer image slices from the archived P2 mark schemes.

For each Paper 2 row already present in dist/p2-parts.js, locate the matching
question heading and lettered part in the mark scheme PDF, then crop the answer
region (question heading -> last marks line) into assets/p2-answers and attach
it as an answerLayouts entry used by the reader's Check answer tab.
"""
import json
import re
import shutil
import sys
from pathlib import Path
import argparse

sys.path.insert(0, str(Path(__file__).resolve().parent / "pylibs"))
import pdfplumber
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
DATA = DIST / "p2-parts.js"
REFERENCE = ROOT / "tools" / "expected-p2-ms-question-pages.json"
OUT_DIR = ROOT / "assets" / "p2-answers"
DPI = 150
BODY_TOP = 60
BODY_BOTTOM = 788
X0, X1_WIDE = 28, 585
X1_NARROW = 556

LABEL_RE = re.compile(r"^\(([a-h])\)$")
COMBINED_RE = re.compile(r"^(\d{1,2})\(([a-h])\)(?:\([ivx]+\))?$")
MARKS_RE = re.compile(r"\[\s*(\d+)\s*\]\s*$")

# Rows whose reference heading page points at a neighbouring question.
OVERRIDES = {
    "9608_w15_22-q1": [(2, 60, 237.9)],
    "9608_s21_22-q5-b": [(10, 91.6, 788), (11, 60, 91.6)],
    "9618_s26_22-q2-c": [(11, 91.6, 788), (12, 60, 91.6)],
}


def load_data():
    raw = DATA.read_text(encoding="utf8").strip()
    return json.loads(raw[len("window.P2_PARTS="):].rstrip(";"))


def page_image(page, cache):
    key = page.page_number
    if key not in cache:
        cache[key] = page.to_image(resolution=DPI).original.convert("RGB")
    return cache[key]


def crop_region(page, y0, y1, dest, cache, x1):
    image = page_image(page, cache)
    scale = image.width / page.width
    top = max(0, round(y0 * scale))
    bottom = min(image.height, round(y1 * scale))
    left = max(0, round(X0 * scale))
    right = min(image.width, round(x1 * scale))
    if bottom - top < 4 or right - left < 4:
        return None
    crop = image.crop((left, top, right, bottom))
    dest.parent.mkdir(parents=True, exist_ok=True)
    crop.save(dest)
    return {
        "src": dest.relative_to(ROOT).as_posix(),
        "page": page.page_number,
        "rect": [X0, round(y0, 2), x1, round(y1, 2)],
        "width": crop.width,
        "height": crop.height,
    }


def span_regions(pages, span, dest_prefix, cache, wide_pages):
    (sp, sy), (ep, ey) = span
    regions = []
    for page_no in range(sp, ep + 1):
        y0 = sy if page_no == sp else BODY_TOP
        y1 = ey if page_no == ep else BODY_BOTTOM
        if y1 - y0 < 4:
            continue
        dest = OUT_DIR / f"{dest_prefix}-p{page_no}.png"
        x1 = X1_WIDE if page_no in wide_pages else X1_NARROW
        record = crop_region(pages[page_no - 1], y0, y1, dest, cache, x1)
        if record:
            regions.append(record)
    return regions


def words_on_page(page):
    return page.extract_words(extra_attrs=["fontname"])


def combined_labels(words):
    """Find the newer mark-scheme row labels such as '1(a)', '2(d)(i)'."""
    out = []
    for page_no, page_words in words.items():
        for word in page_words:
            m = COMBINED_RE.match(word["text"])
            if not m or word["x0"] >= 100 or not (40 < word["top"] < 790):
                continue
            out.append((int(m.group(1)), m.group(2), page_no, word["top"], word["bottom"]))
    out.sort(key=lambda x: (x[2], x[3]))
    return out


def question_number_words(words, wide=False):
    limit = 100 if wide else 62
    out = []
    for page_no, page_words in words.items():
        for word in page_words:
            if not word["text"].isdigit():
                continue
            if 30 <= word["x0"] < limit and 40 < word["top"] < 790:
                out.append((int(word["text"]), page_no, word["top"]))
    out.sort(key=lambda x: (x[1], x[2]))
    return out


def find_question_starts(pages, words, record, max_question, combined, number_words):
    """Map question number -> (page, top), guided by the audit headings."""
    starts = {}
    headings = record.get("markSchemeHeadingPages") or {}
    combined_first = {}
    for number, letter, page_no, top, bottom in combined:
        combined_first.setdefault(number, (page_no, top))
    heading_pages = [p for pages_list in headings.values() for p in pages_list]
    base_page = min(heading_pages) if heading_pages else None
    if base_page is None:
        for page_no, page_words in words.items():
            texts = {w["text"] for w in page_words if w["top"] < 110}
            if {"Question", "Answer", "Marks"} <= texts:
                base_page = page_no
                break
    base_page = base_page or 3
    used_numbers = set()
    for number in range(1, max_question + 1):
        if number in combined_first:
            starts[number] = combined_first[number]
            continue
        candidates = headings.get(str(number)) or []
        found = None
        for page_no in candidates:
            for value, word_page, top in number_words:
                if value == number and word_page == page_no:
                    found = (word_page, top)
                    break
            if found:
                break
        if found:
            starts[number] = found
    last_pos = (base_page, 40)
    for number in range(1, max_question + 1):
        if number in starts:
            last_pos = max(last_pos, starts[number])
            continue
        for value, page_no, top in number_words:
            if value != number or page_no < base_page or (page_no, top) < last_pos:
                continue
            if (value, page_no, top) in used_numbers:
                continue
            starts[number] = (page_no, top)
            used_numbers.add((value, page_no, top))
            last_pos = (page_no, top)
            break
    return starts


def find_labels(words, start, end):
    labels = []
    (sp, sy), (ep, ey) = start, end
    for page_no in range(sp, ep + 1):
        for word in words.get(page_no, []):
            m = LABEL_RE.match(word["text"])
            if not m or word["x0"] > 120:
                continue
            position = (page_no, word["top"])
            if position < (sp, sy) or position >= (ep, ey):
                continue
            labels.append((page_no, word["top"], word["bottom"], m.group(1)))
    labels.sort(key=lambda x: (x[0], x[1]))
    accepted, expected = [], 0
    for label in labels:
        if label[3] == "abcdefgh"[expected]:
            accepted.append(label)
            expected += 1
    return accepted


def find_marks(words, start, end):
    marks = []
    (sp, sy), (ep, ey) = start, end
    for page_no in range(sp, ep + 1):
        for word in words.get(page_no, []):
            text = word["text"]
            bracketed = bool(MARKS_RE.search(text)) and word["x0"] > 350
            cell_value = text.isdigit() and 480 <= word["x0"] <= 520 and 1 <= int(text) <= 30
            if not bracketed and not cell_value:
                continue
            position = (page_no, word["top"])
            if position < (sp, sy) or position >= (ep, ey):
                continue
            marks.append((page_no, word["top"], word["bottom"]))
    marks.sort(key=lambda x: (x[0], x[1]))
    return marks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--paper", help="only process this paper id")
    parser.add_argument("--write", action="store_true", help="rewrite dist/p2-parts.js")
    parser.add_argument("--dry", action="store_true", help="process everything but do not rewrite data")
    args = parser.parse_args()
    data = load_data()
    reference = {row["paper"]: row for row in json.loads(REFERENCE.read_text(encoding="utf8"))["records"]}
    rows_by_paper = {}
    for row in data["questions"]:
        rows_by_paper.setdefault(row["paperId"], []).append(row)
    papers = data["papers"]
    if args.paper:
        papers = [p for p in papers if p["id"] == args.paper]
    answer_layouts = {}
    total = fallback = failed = 0
    for paper in papers:
        paper_id = paper["id"]
        rows = rows_by_paper.get(paper_id, [])
        if not rows or not paper.get("ms"):
            print(f"{paper_id}: no mark scheme, skipping {len(rows)} rows")
            continue
        record = reference.get(paper_id, {})
        max_question = max((row["number"] for row in rows), default=0)
        with pdfplumber.open(ROOT / paper["ms"]) as pdf:
            pages = pdf.pages
            words = {i: words_on_page(page) for i, page in enumerate(pages, 1)}
            wide_pages = {
                page_no
                for page_no, page_words in words.items()
                if any(w["text"] == "Guidance" and w["x0"] > 500 for w in page_words)
            }
            combined = combined_labels(words)
            number_words = question_number_words(words, wide=bool(combined))
            starts = find_question_starts(pages, words, record, max_question, combined, number_words)
            ordered = sorted(starts.items())
            cache = {}
            for row in rows:
                if row["id"] not in OVERRIDES:
                    continue
                regions = []
                for page_no, y0, y1 in OVERRIDES[row["id"]]:
                    dest = OUT_DIR / f"{row['id']}-p{page_no}.png"
                    x1 = X1_WIDE if page_no in wide_pages else X1_NARROW
                    record_region = crop_region(pages[page_no - 1], y0, y1, dest, cache, x1)
                    if record_region:
                        regions.append(record_region)
                if regions:
                    answer_layouts[row["id"]] = {"status": "available", "regions": regions}
                    total += 1
            stats = {"part": 0, "whole": 0, "fallback": 0, "none": 0}
            for idx, (number, start) in enumerate(ordered):
                q_start = (start[0], start[1] - 3)
                if idx + 1 < len(ordered):
                    nxt = ordered[idx + 1][1]
                    q_end = (nxt[0], nxt[1] - 3)
                else:
                    q_end = (len(pages), BODY_BOTTOM)
                combined_for_q = [(page, top, bottom, letter) for (num, letter, page, top, bottom) in combined if num == number]
                labels = []
                seen = set()
                for page, top, bottom, letter in combined_for_q:
                    if letter in seen:
                        continue
                    seen.add(letter)
                    labels.append((page, top, bottom, letter))
                if not labels:
                    labels = find_labels(words, start, q_end)
                marks = find_marks(words, start, q_end)
                for row in [r for r in rows if r["number"] == number]:
                    dest_id = row["id"]
                    if dest_id in answer_layouts:
                        continue
                    if row.get("part") and labels:
                        letter = row["part"]
                        label = next((l for l in labels if l[3] == letter), None)
                        if label:
                            next_label = next((l for l in labels if (l[0], l[1]) > (label[0], label[1])), None)
                            if next_label:
                                # A part can contain nested (i)/(ii) answers; end at the
                                # next lettered part so none of them are cut off.
                                stop = (next_label[0], next_label[1] - 3)
                            else:
                                candidates = [m for m in marks if (label[0], label[1]) <= (m[0], m[1]) < q_end]
                                if candidates:
                                    last = max(candidates, key=lambda m: (m[0], m[1]))
                                    stop = (last[0], last[2] + 3)
                                else:
                                    stop = q_end
                            regions = span_regions(pages, ((label[0], label[1] - 3), stop), dest_id, cache, wide_pages)
                            stats["part"] += 1
                        else:
                            regions = span_regions(pages, (q_start, q_end), dest_id, cache, wide_pages)
                            stats["fallback"] += 1
                            fallback += 1
                            print(f"  fallback {dest_id}")
                    else:
                        regions = span_regions(pages, (q_start, q_end), dest_id, cache, wide_pages)
                        stats["whole"] += 1
                    if regions:
                        answer_layouts[dest_id] = {"status": "available", "regions": regions}
                        total += 1
                    else:
                        stats["none"] += 1
                        failed += 1
                        print(f"  none {dest_id}")
            print(f"{paper_id}: starts={len(starts)} rows={len(rows)} {stats}")
            missing = [row for row in rows if row["id"] not in answer_layouts]
            for row in missing:
                heading_pages = (record.get("markSchemeHeadingPages") or {}).get(str(row["number"])) or []
                if not heading_pages:
                    continue
                page_no = heading_pages[0]
                future = [(p, t) for p, t in starts.values() if (p, t) > (page_no, 40)]
                stop = (min(future)[0], min(future)[1] - 3) if future else (len(pages), BODY_BOTTOM)
                regions = span_regions(pages, ((page_no, BODY_TOP), stop), row["id"], cache, wide_pages)
                if regions:
                    answer_layouts[row["id"]] = {"status": "available", "regions": regions}
                    total += 1
                    print(f"  heading fallback {row['id']}")
            still_missing = [row["id"] for row in rows if row["id"] not in answer_layouts]
            if still_missing:
                print(f"  ! no answer found for {len(still_missing)} rows: {still_missing[:8]}")
    if args.paper and not args.write:
        preview = ROOT / "tools" / f"_preview-answers-{args.paper}.json"
        preview.write_text(json.dumps(answer_layouts, ensure_ascii=False, indent=1), encoding="utf8")
        print(f"preview written to {preview}")
        print(f"answer rows: {total}, fallback whole-question: {fallback}, failed: {failed}")
        return
    if args.dry:
        print(f"DRY RUN: answer rows {total}, fallback whole-question {fallback}, failed {failed}")
        return
    if args.paper:
        merged = dict(data.get("answerLayouts") or {})
        merged.update(answer_layouts)
        answer_layouts = merged
    data["answerLayouts"] = answer_layouts
    backup = ROOT / "tools" / "_p2-parts.backup.js"
    if not backup.exists():
        shutil.copyfile(DATA, backup)
    DATA.write_text("window.P2_PARTS=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf8")
    print(f"answer rows: {total}, fallback whole-question: {fallback}, failed: {failed}")
    print(f"wrote {DATA}")


if __name__ == "__main__":
    main()
