"""Build a question-level Paper 2 index from the locally archived PDFs.

Text is extracted with pypdf. Each question stores its original PDF page range;
the PDF remains the authoritative visual source for diagrams and exact layout.
"""
import json, re
from pathlib import Path
import pdfplumber

ROOT = Path(__file__).resolve().parents[1]
PAPERS = []
QUESTIONS = []
QUESTION_LAYOUTS = {}

def save_question_regions(pdf_path, paper_id, question_number, first_page, next_start):
    """Rasterize each page slice belonging to a whole numbered question."""
    regions=[]
    with pdfplumber.open(pdf_path) as pdf:
        last_page = next_start[0] if next_start else len(pdf.pages)
        for page_no in range(first_page, last_page + 1):
            page=pdf.pages[page_no-1]
            if page_no == first_page:
                y0=max(0, next((w['top'] for w in page.extract_words(extra_attrs=['fontname'])
                    if w['text'].isdigit() and int(w['text']) == question_number and 38 <= w['x0'] <= 62), 50)-3)
            else:
                # Keep the complete continuation header/body; Cambridge questions
                # can begin near the top margin and diagrams/tables lack text bounds.
                y0=38
            if next_start and page_no == next_start[0]:
                y1=min(page.height, next_start[1]-3)
            else:
                y1=max(y0+1, page.height-38)
            if y1 <= y0: continue
            image=page.crop((0,y0,page.width,y1)).to_image(resolution=150)
            name=f"{paper_id}-q{question_number}-p{page_no}.png"
            target=ROOT/'assets'/'p2-questions'/name
            target.parent.mkdir(parents=True,exist_ok=True)
            image.save(target)
            regions.append({'src':f'assets/p2-questions/{name}','page':page_no,
                'rect':[0,round(y0,2),round(page.width,2),round(y1,2)],
                'width':image.original.size[0],'height':image.original.size[1]})
    return {'pages':regions}

def extract(path):
    pdf=pdfplumber.open(path)
    return pdf, [(i + 1, page, page.extract_words(extra_attrs=["fontname"])) for i, page in enumerate(pdf.pages)]

def find_questions(pages):
    # Paper 2 QPs start numbered questions with a lettered subpart. Restrict
    # matching to early/middle page text; footer strings do not fit this pattern.
    starts = []
    for page, pdfpage, words in pages:
        # Cambridge question number is in its own left margin column. The
        # y-range excludes page number/footer; next-question boundary is page-level.
        for word in words:
            font=word.get('fontname','').lower()
            if not 38 <= word['x0'] <= 62 or not 30 < word['top'] < 760 or not word['text'].isdigit() or not ('bold' in font or 'allandnone' in font):
                continue
            n = int(word['text'])
            if 1 <= n <= 20:
                starts.append((n, page, word['top']))
    # A question may continue over pages; deduplicate repeated heading extraction.
    unique=[]; expected=1
    for row in sorted(starts,key=lambda x:(x[1],x[2])):
        if row[0]==expected:
            unique.append(row); expected+=1
    result = []
    for idx, (n, page, top) in enumerate(unique):
        next_start=unique[idx+1] if idx+1<len(unique) else None
        end_page=next_start[1] if next_start else len(pages)
        chunks = []
        for p, pdfpage, words in pages:
            if page <= p <= end_page:
                y0=top if p==page else 75
                y1=next_start[2] if next_start and p==end_page else pdfpage.height-45
                if y1>y0: chunks.append(pdfpage.crop((0,y0,pdfpage.width,y1)).extract_text() or "")
        body = "\n".join(chunks).strip()
        result.append((n, page, end_page, body))
    return result

def main():
    reference=json.loads((ROOT/"tools"/"expected-p2-ms-question-pages.json").read_text(encoding="utf8"))
    expected={r["paper"]:r for r in reference["records"]}
    for syllabus in ("9608", "9618"):
        for qp in sorted((ROOT / "pastpapers" / syllabus).glob("*/*_qp_2*.pdf")):
            # component must be exactly 21-23; avoid inserts and component 20x.
            m = re.search(r"(\d{4})_([sw]\d{2})_qp_(2[1-3])\.pdf$", qp.name)
            if not m: continue
            code, session, component = m.groups()
            ms = qp.with_name(f"{code}_{session}_ms_{component}.pdf")
            pdf, pages = extract(qp)
            parsed = find_questions(pages)
            starts=[]
            for page_no,pdfpage,words in pages:
                for word in words:
                    font=word.get('fontname','').lower()
                    if 38 <= word['x0'] <= 62 and 30 < word['top'] < 760 and word['text'].isdigit() and ('bold' in font or 'allandnone' in font) and 1 <= int(word['text']) <= 20:
                        starts.append((int(word['text']),page_no,word['top']))
            unique=[]; expected_n=1
            for row in sorted(starts,key=lambda x:(x[1],x[2])):
                if row[0]==expected_n: unique.append(row); expected_n+=1
            pdf.close()
            paper_id = f"{code}_{session}_{component}"
            audit=expected[paper_id]
            if len(parsed)!=audit["maxQuestion"]:
                print(f"COUNT REVIEW {paper_id}: extracted {len(parsed)}, MS reference {audit['maxQuestion']}")
            PAPERS.append({"id":paper_id,"syllabus":code,"year":int("20"+session[1:]),
                "session":"May/June" if session[0]=="s" else "October/November",
                "component":component,"qp":qp.relative_to(ROOT).as_posix(),
                "ms":ms.relative_to(ROOT).as_posix() if ms.exists() else None,
                "questionCount":len(parsed),"pageCount":len(pages),"extractionFlags":["pdfplumber text; confirm visual details in source PDF"],"msQuestionPages":audit["questionPages"]})
            for n, first, last, body in parsed:
                qid=f"{paper_id}-q{n}"
                next_start=unique[n][1:] if n < len(unique) else None
                QUESTION_LAYOUTS[qid]=save_question_regions(qp,paper_id,n,first,next_start)
                QUESTIONS.append({"id":qid,"paperId":paper_id,"number":n,
                    "text":body,"preview":body[:500],"topics":[],"parts":[],
                    "pages":[{"page":p} for p in range(first,last+1)],
                    "parentId":f"{paper_id}-q{n}","part":None,"displayNumber":str(n),
                    "msPage":(audit["questionPages"].get(str(n)) or [None])[0],
                    "partOrder":0,"promptText":body,"contextText":""})
    out=ROOT / "dist" / "p2-data.js"
    out.write_text("window.P2_DATA="+json.dumps({"papers":PAPERS,"questions":QUESTIONS,"questionLayouts":QUESTION_LAYOUTS},ensure_ascii=False,separators=(",",":"))+";\n",encoding="utf8")
    print(f"Wrote {out}: {len(PAPERS)} papers, {len(QUESTIONS)} questions")
    print("Question counts by syllabus:", {s:sum(q['syllabus']==s for q in PAPERS) for s in ("9608","9618")})
    for q in QUESTIONS[:2]: print(q['id'],q['pages'][0]['page'],q['text'][:220].replace('\n',' | '))

if __name__ == "__main__": main()
