"""Split each P2 numbered question into one slice per lettered sub-question.

The existing whole-question raster images remain the pixel source.  Text
coordinates from the PDF locate the '(a)' / '(b)' labels and the final '[n]'
marks line of each part, so each saved crop runs from the part label to its
marks.  The question stem before '(a)' is saved once per question and attached
as shared context to every part, matching the P1 reader layout.

Usage:
    python tools/split_p2_parts.py --paper 9608_s15_21   # inspect one paper
    python tools/split_p2_parts.py --write               # all papers + data
"""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

try:
    import pdfplumber
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent / "pylibs"))
    import pdfplumber
import pdfplumber
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
DATA = DIST / "p2-data.js"
OUT_DATA = DIST / "p2-parts.js"
PARTS_DIR = ROOT / "assets" / "p2-parts"

LABEL_RE = re.compile(r"^\(([a-h])\)$")
MARKS_RE = re.compile(r"\[\s*(\d+)\s*\]\s*$")
TEXT_LABEL_RE = re.compile(r"(?m)^[ \t]*\(([a-h])\)")


def load_data():
    raw = DATA.read_text(encoding="utf8").strip()
    return json.loads(raw[len("window.P2_DATA="):].rstrip(";"))


def page_words(pdf, page_no, cache):
    if page_no not in cache:
        page = pdf.pages[page_no - 1]
        cache[page_no] = page.extract_words(extra_attrs=["fontname"])
    return cache[page_no]


def question_bounds(questions, layouts, paper_id):
    """Return {qid: (start_page, start_top, end_page, end_top)} in reading order."""
    rows = [q for q in questions if q["paperId"] == paper_id]
    rows.sort(key=lambda q: q["number"])
    bounds = {}
    for i, q in enumerate(rows):
        layout = layouts.get(q["id"]) or {}
        first = (layout.get("pages") or [{}])[0]
        start_page = first.get("page") or q["pages"][0]["page"]
        start_top = (first.get("rect") or [0, 35])[1] + 3
        if i + 1 < len(rows):
            nxt = rows[i + 1]
            nl = (layouts.get(nxt["id"]) or {}).get("pages") or [{}]
            end_page = nl[0].get("page") or nxt["pages"][0]["page"]
            end_top = (nl[0].get("rect") or [0, 35])[1] + 3
        else:
            end_page, end_top = 10 ** 6, 10 ** 6
        bounds[q["id"]] = (start_page, start_top, end_page, end_top, q)
    return bounds


def in_question(pos, start, end):
    page, top = pos
    sp, st, ep, et = start[0], start[1], end[0], end[1]
    if page < sp or page > ep:
        return False
    if page == sp and top < st - 1:
        return False
    if page == ep and top >= et - 1:
        return False
    return True


def find_parts(words, start, end):
    """Top-level lettered labels, in a,b,c... order."""
    candidates = []
    for page_no in range(start[0], min(end[0], max(words)) + 1):
        for w in words.get(page_no, []):
            m = LABEL_RE.match(w["text"])
            if not m or w["x0"] > 100:
                continue
            if in_question((page_no, w["top"]), start, end):
                candidates.append((page_no, w["top"], w["bottom"], m.group(1)))
    candidates.sort(key=lambda x: (x[0], x[1]))
    accepted, expected = [], 0
    alphabet = "abcdefgh"
    for cand in candidates:
        if expected >= len(alphabet):
            print(f"  ! more than {len(alphabet)} letter labels in question; ignoring overflow")
            break
        if cand[3] == alphabet[expected]:
            accepted.append(cand)
            expected += 1
    return accepted


def find_marks(words, start, end):
    marks = []
    for page_no in range(start[0], min(end[0], max(words)) + 1):
        for w in words.get(page_no, []):
            m = MARKS_RE.search(w["text"])
            if not m:
                continue
            if in_question((page_no, w["top"]), start, end):
                marks.append((page_no, w["top"], w["bottom"]))
    marks.sort(key=lambda x: (x[0], x[1]))
    return marks


def regions(start, end):
    (sp, sy), (ep, ey) = start, end
    out = []
    for page_no in range(sp, ep + 1):
        y0 = sy if page_no == sp else 35
        y1 = ey if page_no == ep else 804
        if y1 - y0 >= 4:
            out.append((page_no, y0, y1))
    return out


def crop_region(entry, y0, y1, dest):
    """Crop a PDF-coordinate region out of a saved whole-question page image.

    Bounds match the P1 slices, retaining the right margin for mark values.
    Continuation pages start at y=35 to preserve labels/stems near the header.
    """
    rect = entry["rect"]
    sx = entry["width"] / (rect[2] - rect[0])
    sy = entry["height"] / (rect[3] - rect[1])
    if y0 < rect[1] - 1 or y1 > rect[3] + 1:
        print(f"  ! crop {dest.name}: y {y0:.1f}..{y1:.1f} outside image {rect[1]:.1f}..{rect[3]:.1f}")
    x0, x1 = 38, rect[2] - 20
    left = max(0, round((x0 - rect[0]) * sx))
    right = min(entry["width"], round((x1 - rect[0]) * sx))
    top = max(0, round((y0 - rect[1]) * sy))
    bottom = min(entry["height"], round((y1 - rect[1]) * sy))
    if bottom - top < 4 or right - left < 4:
        return None
    with Image.open(ROOT / entry["src"]) as image:
        crop = image.crop((left, top, right, bottom)).convert("RGB")
        crop.save(dest)
    return {
        "src": dest.relative_to(ROOT).as_posix(),
        "page": entry["page"],
        "rect": [x0, round(y0, 2), round(x1, 2), round(y1, 2)],
        "width": crop.width,
        "height": crop.height,
    }


def region_text(pages, span):
    chunks = []
    for page_no, y0, y1 in regions(*span):
        page = pages[page_no]
        try:
            text = page.crop((38, y0, page.width - 30, y1)).extract_text() or ""
        except Exception:
            text = ""
        chunks.append(text)
    text = "\n".join(chunks)
    lines = []
    for line in text.splitlines():
        line = line.rstrip()
        if re.match(r"^\s*©", line):
            continue
        if re.fullmatch(r"\s*\[Turn over\s*", line):
            continue
        if re.match(r"^\s*Question \d+\([a-z]\) continues on page \d+", line):
            continue
        if re.fullmatch(r"\s*\.{8,}\s*", line):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def build_regions(entries_by_page, pages, span, name_prefix, part_name):
    out, texts = [], []
    for page_no, y0, y1 in regions(*span):
        entry = entries_by_page.get(page_no)
        if not entry:
            print(f"  ! no source image for page {page_no} ({name_prefix})")
            continue
        dest = PARTS_DIR / f"{name_prefix}-{part_name}-p{page_no}.png"
        rec = crop_region(entry, y0, y1, dest)
        if rec:
            out.append(rec)
            texts.append(region_text(pages, ((page_no, y0), (page_no, y1))))
    return out, "\n".join(t for t in texts if t).strip()


def text_parts(prompt):
    """Slice prompt text at its lettered labels, in a,b,c... order."""
    matches, expected = [], 0
    for m in TEXT_LABEL_RE.finditer(prompt or ""):
        if m.group(1) == "abcdefgh"[expected]:
            matches.append((m.group(1), m.start()))
            expected += 1
    parts = {}
    for i, (letter, pos) in enumerate(matches):
        end = matches[i + 1][1] if i + 1 < len(matches) else len(prompt)
        parts[letter] = prompt[pos:end].strip()
    stem = prompt[: matches[0][1]].strip() if matches else ""
    # Drop the leading question number so the shared stem starts with its text.
    stem = re.sub(r"^\d+\s+", "", stem).strip()
    return parts, stem


def split_paper(paper, questions, layouts, words, pages, data):
    split_rows, split_layouts = [], {}
    kept = 0
    for qid, (sp, st, ep, et, q) in question_bounds(questions, layouts, paper["id"]).items():
        start, end = (sp, st), (ep, et)
        labels = find_parts(words, start, end)
        prompt = q.get("promptText") or q.get("text") or ""
        if not labels:
            kept += 1
            if re.search(r"(?m)^[ \t]*\(a\)", prompt):
                print(f"  ! {qid}: text has (a) but no label found in PDF")
            split_rows.append(q)
            split_layouts[qid] = layouts[qid]
            continue
        marks = find_marks(words, start, end)
        # Question end for the final part: next question top, not page bottom.
        qend = (end[0], end[1])
        entries = {p["page"]: p for p in layouts[qid]["pages"]}
        last_page = max(entries) if entries else sp

        contexts, context_text = [], ""
        if (labels[0][0], labels[0][1]) > (sp, st + 4):
            contexts, context_text = build_regions(
                entries, pages, ((sp, st - 3), (labels[0][0], labels[0][1] - 3)), qid, "stem")
            context_text = re.sub(r"^\d+\s+", "", context_text).strip()

        p2rows = []
        for i, (page_no, top, bottom, letter) in enumerate(labels):
            nxt = labels[i + 1] if i + 1 < len(labels) else None
            nstart = (nxt[0], nxt[1]) if nxt else qend
            cand = [m for m in marks if in_question((m[0], m[1]), (page_no, top - 1), nstart)]
            if cand:
                mend = max(cand, key=lambda m: (m[0], m[1]))
                stop = (mend[0], mend[2] + 3)
            else:
                stop = (nstart[0], nstart[1] - 3) if nxt else (last_page, 807)
            part_span = ((page_no, top - 3), stop)
            part_regions, part_text = build_regions(entries, pages, part_span, qid, letter)
            if not part_regions:
                print(f"  ! no regions for {qid}({letter})")
                p2rows = []
                break
            if not part_text.startswith(f"({letter})"):
                part_text = f"({letter}) {part_text}".strip()
            pid = f"{qid}-{letter}"
            pid = f"{qid}-{letter}"
            row = dict(q)
            row.update({
                "id": pid,
                "parentId": qid,
                "part": letter,
                "displayNumber": f"{q['number']}({letter})",
                "partOrder": i,
                "promptText": part_text,
                "text": part_text,
                "preview": part_text[:500],
                "contextText": context_text,
                "pages": [{"page": r["page"], "rect": r["rect"]} for r in part_regions],
                "parts": [{"label": f"({letter})", "text": part_text, "topics": []}],
            })
            p2rows.append(row)
            split_layouts[pid] = {
                "pages": part_regions,
                "context": contexts,
                "contextSources": ["stem"] if contexts else [],
            }
        if not p2rows:
            # A partial split is worse than the complete original question.
            split_rows = [r for r in split_rows if r.get("parentId") != qid]
            split_layouts = {k: v for k, v in split_layouts.items() if not k.startswith(qid + "-")}
            split_rows.append(q)
            split_layouts[qid] = layouts[qid]
            kept += 1
        else:
            split_rows.extend(p2rows)
        print(f"  {qid}: {[l[3] for l in labels]}  stem={'yes' if contexts else 'no'}")
    return split_rows, split_layouts, kept


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paper", help="only process this paper id")
    ap.add_argument("--write", action="store_true", help="write dist/p2-parts.js (preserve p2-data.js)")
    ap.add_argument("--dry", action="store_true", help="process all papers but do not rewrite data")
    args = ap.parse_args()

    data = load_data()
    layouts = data["questionLayouts"]
    papers = data["papers"]
    if args.paper:
        papers = [p for p in papers if p["id"] == args.paper]

    PARTS_DIR.mkdir(parents=True, exist_ok=True)
    new_rows, new_layouts = [], {}
    for paper in papers:
        print(f"\n== {paper['id']}")
        with pdfplumber.open(ROOT / paper["qp"]) as pdf:
            words, pages = {}, {}
            # Extract every page once; cheap enough and avoids repeated work.
            for i, page in enumerate(pdf.pages, 1):
                pages[i] = page
                words[i] = page.extract_words(extra_attrs=["fontname"])
            rows, lays, kept = split_paper(paper, data["questions"], layouts, words, pages, data)
        print(f"  -> {len(rows)} rows ({kept} kept whole)")
        new_rows.extend(rows)
        new_layouts.update(lays)

    if args.paper and not args.write:
        out = ROOT / "tools" / f"_preview-{args.paper}.json"
        out.write_text(json.dumps({"questions": new_rows, "questionLayouts": new_layouts}, ensure_ascii=False), encoding="utf8")
        print(f"\nPreview written to {out}")
        return

    if args.dry:
        split_q = sum(1 for q in new_rows if q.get("part"))
        print(f"\nDRY RUN: {len(new_rows)} rows ({split_q} part rows), {len(new_layouts)} layouts")
        print("Original questions:", len(data["questions"]), "->", len(new_rows))
        return

    # For a single-paper patch, preserve existing generated records for all
    # other papers; on a full run, all source rows have been regenerated.
    processed = {p["id"] for p in papers}
    if args.paper and OUT_DATA.exists():
        raw = OUT_DATA.read_text(encoding="utf8").strip()
        existing = json.loads(raw[len("window.P2_PARTS="):].rstrip(";"))
        preserved = [q for q in existing["questions"] if q["paperId"] not in processed]
        new_rows.extend(preserved)
        preserved_ids = {q["id"] for q in preserved}
        new_layouts.update({k: v for k, v in existing["questionLayouts"].items() if k in preserved_ids})
    else:
        for q in data["questions"]:
            if q["paperId"] not in processed:
                new_rows.append(q)
                new_layouts[q["id"]] = layouts[q["id"]]

    # Preserve original question order: by paper order, then number, then part.
    paper_order = {p["id"]: i for i, p in enumerate(data["papers"])}
    new_rows.sort(key=lambda q: (paper_order.get(q["paperId"], 999), q["number"], q.get("partOrder", 0)))
    out = {"papers": data["papers"], "questions": new_rows, "questionLayouts": new_layouts}
    backup = ROOT / "tools" / "_p2-data.backup.js"
    if not backup.exists():
        shutil.copyfile(DATA, backup)
    OUT_DATA.write_text("window.P2_PARTS=" + json.dumps(out, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf8")
    print(f"\nWrote {OUT_DATA}: {len(new_rows)} question rows, {len(new_layouts)} layouts")
    print("Original questions:", len(data["questions"]), "->", len(new_rows))


if __name__ == "__main__":
    main()
