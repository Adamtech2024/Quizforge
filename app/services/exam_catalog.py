"""Exam board catalogue and past-paper index.

The catalogue covers major school-leaving, university-entrance, and
vocational exam boards worldwide. Past-paper entries point at each board's
official archive rather than mirroring copyrighted papers, and each entry can
be launched into QuizForge practice tools.
"""

from __future__ import annotations

import re
from typing import Any

DEFAULT_YEARS = (2025, 2024, 2023, 2022, 2021)


def _board(
    board_id: str,
    name: str,
    region: str,
    level: str,
    desc: str,
    subjects: list[str],
    url: str,
    years: tuple[int, ...] = DEFAULT_YEARS,
) -> dict[str, Any]:
    return {
        "id": board_id,
        "name": name,
        "region": region,
        "level": level,
        "desc": desc,
        "subjects": subjects,
        "years": list(years),
        "pastPapersUrl": url,
    }


EXAM_BOARDS: list[dict[str, Any]] = [
    # ── Ireland ──────────────────────────────────────────────────────────
    _board("leaving-cert", "Leaving Cert", "Ireland", "Higher / Ordinary",
           "Structured long-question exam prep matched to Irish senior-cycle marking conventions.",
           ["Mathematics", "Biology", "Chemistry", "Physics", "Geography", "History", "English", "Irish", "Business", "Economics", "Accounting", "Computer Science", "French", "German"],
           "https://www.examinations.ie/exammaterialarchive/"),
    _board("junior-cert", "Junior Cycle", "Ireland", "Junior Cert",
           "Foundational skills, short-answer drills, and clear worked examples for core subjects.",
           ["Mathematics", "Science", "Geography", "History", "English", "Irish", "Business Studies", "French", "German", "Music", "Art", "Home Economics"],
           "https://www.examinations.ie/exammaterialarchive/"),
    # ── United Kingdom ───────────────────────────────────────────────────
    _board("gcse", "GCSE", "UK", "Ages 14–16",
           "AQA, Edexcel, OCR, and WJEC style structured questions, shorter marks, and extended responses.",
           ["Mathematics", "Biology", "Chemistry", "Physics", "Combined Science", "English Language", "English Literature", "History", "Geography", "Computer Science", "Economics", "Business", "French", "Spanish", "Religious Studies", "Psychology", "Sociology", "DT", "Music", "Art"],
           "https://www.aqa.org.uk/find-past-papers-and-mark-schemes"),
    _board("a-level", "A-Level", "UK", "Ages 16–18",
           "Deep analytical mock papers with synoptic essays, multi-step calculations, and mark schemes.",
           ["Mathematics", "Further Mathematics", "Physics", "Chemistry", "Biology", "Economics", "History", "Geography", "Computer Science", "Psychology", "Sociology", "English Literature", "Business", "Law", "Politics"],
           "https://www.aqa.org.uk/find-past-papers-and-mark-schemes"),
    _board("igcse", "Cambridge IGCSE", "International", "Ages 14–16",
           "International GCSE papers with command-word practice and structured mark schemes.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "English", "Economics", "Business Studies", "ICT", "Geography", "History"],
           "https://www.cambridgeinternational.org/programmes-and-qualifications/cambridge-upper-secondary/cambridge-igcse/"),
    _board("cambridge-alevel", "Cambridge International A-Level", "International", "Ages 16–18",
           "Cambridge International AS & A Level style questions across STEM and humanities.",
           ["Mathematics", "Further Mathematics", "Physics", "Chemistry", "Biology", "Economics", "Computer Science", "Business", "Psychology", "History"],
           "https://www.cambridgeinternational.org/programmes-and-qualifications/cambridge-advanced/cambridge-international-as-and-a-levels/"),
    _board("national-5", "Scottish National 5", "UK", "Scotland",
           "SQA National 5 style questions with knowledge, skills, and assignment practice.",
           ["Mathematics", "Biology", "Chemistry", "Physics", "English", "History", "Geography", "Modern Studies", "Computing Science", "Business Management"],
           "https://www.sqa.org.uk/pastpapers/findpastpapers.htm"),
    _board("scottish-highers", "Scottish Highers", "UK", "Scotland",
           "SQA Higher and Advanced Higher style extended-response and problem-solving practice.",
           ["Mathematics", "Biology", "Chemistry", "Physics", "English", "History", "Geography", "Economics", "Computing Science", "Business Management"],
           "https://www.sqa.org.uk/pastpapers/findpastpapers.htm"),
    _board("wjec", "WJEC / Eduqas", "UK", "Wales",
           "Welsh exam board style questions for GCSE and A-Level specifications.",
           ["Mathematics", "Biology", "Chemistry", "Physics", "English", "Welsh", "History", "Geography", "Computer Science"],
           "https://www.wjec.co.uk/home/past-papers/"),
    _board("btec", "BTEC", "UK", "Vocational",
           "Applied and vocational coursework and exam-style tasks across BTEC pathways.",
           ["Applied Science", "Business", "Computing", "Health & Social Care", "Engineering", "Sport", "Travel & Tourism"],
           "https://qualifications.pearson.com/en/support/support-topics/exams/past-papers.html?Qualification-Family=BTEC-"),
    # ── United States ────────────────────────────────────────────────────
    _board("sat", "SAT", "US", "Digital SAT",
           "Reading & Writing evidence drills plus timed quantitative problem-solving sets.",
           ["Mathematics", "Reading & Writing", "General"],
           "https://satsuite.collegeboard.org/practice/practice-tests/paper"),
    _board("psat", "PSAT/NMSQT", "US", "High school",
           "PSAT Reading & Writing and Math practice with National Merit style timing.",
           ["Mathematics", "Reading & Writing"],
           "https://satsuite.collegeboard.org/practice/practice-tests/paper"),
    _board("act", "ACT", "US", "College prep",
           "Fast-paced English, Math, Reading, and Science reasoning practice under exam timing.",
           ["Mathematics", "English", "Reading", "Science", "Writing"],
           "https://www.act.org/content/act/en/products-and-services/the-act/test-preparation/free-act-test-prep.html"),
    _board("ap", "AP Exams", "US", "College Board",
           "MCQ drills paired with FRQ practice rubrics across AP courses.",
           ["Mathematics", "Computer Science", "Physics", "Chemistry", "Biology", "Environmental Science", "History", "English Literature", "English Language", "Economics", "Psychology", "Statistics", "Calculus", "Spanish", "French"],
           "https://apcentral.collegeboard.org/courses/past-exam-questions"),
    _board("ged", "GED", "US", "High school equivalency",
           "Reasoning through language arts, mathematical reasoning, science, and social studies.",
           ["Mathematics", "Language Arts", "Science", "Social Studies"],
           "https://www.ged.com/"),
    _board("hiset", "HiSET", "US", "High school equivalency",
           "High school equivalency exam practice across five subject areas.",
           ["Mathematics", "Language Arts", "Science", "Social Studies", "Writing"],
           "https://hiset.org/"),
    # ── Canada ───────────────────────────────────────────────────────────
    _board("alberta-diploma", "Alberta Diploma", "Canada", "Grade 12",
           "Alberta diploma exam-style questions for core Grade 12 courses.",
           ["Mathematics", "Biology", "Chemistry", "Physics", "English", "Social Studies", "Science"],
           "https://www.alberta.ca/"),
    _board("ontario-ossd", "Ontario OSSLT / OSSD", "Canada", "Grade 12",
           "Ontario secondary literacy and course-based practice.",
           ["English", "Mathematics", "Biology", "Chemistry", "Physics", "Canadian History", "Geography"],
           "https://www.eqao.com/the-assessments/osslt/"),
    _board("bc-provincial", "British Columbia Provincial", "Canada", "Grade 12",
           "BC provincial assessment style literacy and numeracy practice.",
           ["English", "Mathematics", "Biology", "Chemistry", "Physics", "Social Studies"],
           "https://www2.gov.bc.ca/"),
    # ── Australia & New Zealand ──────────────────────────────────────────
    _board("hsc", "HSC (NSW)", "Australia", "Year 12",
           "NSW Higher School Certificate style papers with extended responses.",
           ["Mathematics", "Biology", "Chemistry", "Physics", "English", "Economics", "Business Studies", "History", "Geography", "Legal Studies"],
           "https://www.nsw.gov.au/education-and-training/nesa/curriculum/hsc-exam-papers"),
    _board("vce", "VCE (Victoria)", "Australia", "Year 12",
           "Victorian Certificate of Education style exams and study designs.",
           ["Mathematical Methods", "Specialist Mathematics", "Biology", "Chemistry", "Physics", "English", "Economics", "Accounting", "History"],
           "https://vcaa.vic.edu.au/assessment/vce/examination-specifications-past-examinations-and-examination-reports/vce-examination-materials-index"),
    _board("qce", "QCE (Queensland)", "Australia", "Year 12",
           "Queensland Certificate of Education external assessment practice.",
           ["Mathematical Methods", "Biology", "Chemistry", "Physics", "English", "Economics", "Modern History"],
           "https://www.qcaa.qld.edu.au/"),
    _board("wace", "WACE (Western Australia)", "Australia", "Year 12",
           "Western Australian Certificate of Education ATAR exam practice.",
           ["Mathematics", "Biology", "Chemistry", "Physics", "English", "Economics", "History"],
           "https://www.scsa.wa.edu.au/"),
    _board("sace", "SACE (South Australia)", "Australia", "Year 12",
           "South Australian Certificate of Education style assessment.",
           ["Mathematics", "Biology", "Chemistry", "Physics", "English", "Economics", "History"],
           "https://www.sace.sa.edu.au/"),
    _board("ncea", "NCEA", "New Zealand", "Level 1–3",
           "New Zealand NCEA style internal and external assessment practice.",
           ["Mathematics", "Biology", "Chemistry", "Physics", "English", "History", "Geography", "Economics"],
           "https://www.nzqa.govt.nz/"),
    # ── India ────────────────────────────────────────────────────────────
    _board("jee", "JEE Main & Advanced", "India", "Engineering",
           "High-rigour conceptual problems across Physics, Chemistry, and Mathematics.",
           ["Mathematics", "Physics", "Chemistry"],
           "https://nta.ac.in/"),
    _board("neet", "NEET", "India", "Medical",
           "High-yield Biology, Chemistry, and Physics recall and application practice.",
           ["Biology", "Chemistry", "Physics"],
           "https://nta.ac.in/"),
    _board("cbse-10", "CBSE Class 10", "India", "Board exam",
           "CBSE Class 10 style competency-based and case-study questions.",
           ["Mathematics", "Science", "Social Science", "English", "Hindi"],
           "https://cbse.gov.in/"),
    _board("cbse-12", "CBSE Class 12", "India", "Board exam",
           "CBSE Class 12 style long-answer and application questions.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Accountancy", "Business Studies", "Economics", "English", "History", "Political Science", "Computer Science"],
           "https://cbse.gov.in/"),
    _board("icse", "ICSE / ISC", "India", "CISCE",
           "ICSE and ISC style structured questions with detailed marking schemes.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "English", "History", "Geography", "Economics", "Computer Applications"],
           "https://cisce.org/"),
    _board("cuet", "CUET (UG)", "India", "University entrance",
           "Central University Entrance Test domain and general-test practice.",
           ["General Test", "Mathematics", "Physics", "Chemistry", "Biology", "Economics", "History", "Political Science", "English"],
           "https://nta.ac.in/"),
    _board("gate", "GATE", "India", "Postgraduate engineering",
           "Graduate Aptitude Test in Engineering style technical questions.",
           ["Computer Science", "Electronics", "Mechanical Engineering", "Civil Engineering", "Electrical Engineering", "Mathematics"],
           "https://gate.iitb.ac.in/"),
    # ── Europe ───────────────────────────────────────────────────────────
    _board("abitur", "Abitur", "Europe", "Germany",
           "Analytic and essay-based upper-secondary revision across science and humanities.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "History", "Economics", "German", "English", "Politics"],
           "https://www.kmk.org/"),
    _board("bac", "Baccalauréat", "Europe", "France",
           "Structured synthesis, dissertation planning, and quantitative exercises.",
           ["Mathematics", "Physics", "Chemistry", "Economics", "History", "English", "French", "Philosophy", "SVT"],
           "https://www.education.gouv.fr/"),
    _board("matura", "Matura", "Europe", "Poland",
           "Polish Matura style extended and short-answer exam practice.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Polish", "English", "History", "Geography", "Economics"],
           "https://cke.gov.pl/"),
    _board("maturita", "Maturità", "Europe", "Italy",
           "Italian Maturità style written and oral exam preparation.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Italian", "History", "Philosophy", "English", "Economics"],
           "https://www.mim.gov.it/"),
    _board("selectividad", "Selectividad / EBAU", "Europe", "Spain",
           "Spanish university access exam style questions and timed papers.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "History", "Spanish", "English", "Economics", "Geography"],
           "https://www.educacionyfp.gob.es/"),
    _board("exames-nacionais", "Exames Nacionais", "Europe", "Portugal",
           "Portuguese national exam style questions for secondary subjects.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Portuguese", "History", "Geography", "Economics", "English"],
           "https://iave.pt/provas-e-exames/arquivo/arquivo-provas-e-exames-finais-nacionais-es/"),
    _board("vwo", "VWO / Eindexamen", "Europe", "Netherlands",
           "Dutch secondary final exam style questions and open responses.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Dutch", "English", "History", "Economics"],
           "https://www.duo.nl/"),
    _board("ege", "ЕГЭ (EGE)", "Europe", "Russia",
           "Russian Unified State Exam style tasks across school subjects.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Russian", "History", "Social Studies", "English", "Computer Science"],
           "https://fipi.ru/ege"),
    _board("nmt", "НМТ (NMT)", "Europe", "Ukraine",
           "Ukrainian National Multi-subject Test style questions.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Ukrainian", "History", "English"],
           "https://testportal.gov.ua/"),
    _board("panhellenic", "Panhellenic Exams", "Europe", "Greece",
           "Greek university entrance exam style structured questions.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Ancient Greek", "History", "Economics", "English"],
           "https://www.minedu.gov.gr/"),
    _board("yks", "YKS", "Europe", "Türkiye",
           "Turkish university entrance exam TYT / AYT practice.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Turkish", "History", "Geography", "English"],
           "https://www.osym.gov.tr/"),
    _board("nationella-prov", "Nationella prov", "Europe", "Sweden",
           "Swedish national test style written and oral assessment practice.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Swedish", "English", "History", "Economics"],
           "https://www.skolverket.se/"),
    _board("maturita-cz", "Maturita (Czechia)", "Europe", "Czech Republic",
           "Czech maturita style didactic tests and oral topics.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Czech", "English", "History", "Economics"],
           "https://www.cermat.cz/"),
    # ── Asia ─────────────────────────────────────────────────────────────
    _board("gaokao", "Gaokao", "Asia", "China",
           "Chinese National College Entrance Examination style problems.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Chinese", "English", "History", "Geography", "Politics"],
           "https://www.neea.edu.cn/"),
    _board("csat", "CSAT / Suneung", "Asia", "South Korea",
           "Korean College Scholastic Ability Test style questions.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Korean", "English", "History", "Social Studies"],
           "https://www.keis.or.kr/"),
    _board("common-test", "Common Test (Japan)", "Asia", "Japan",
           "Japanese university entrance common test style questions.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Japanese", "English", "History", "Geography", "Civics"],
           "https://www.dnc.ac.jp/"),
    _board("utbk", "UTBK-SNBT", "Asia", "Indonesia",
           "Indonesian university entrance test style literacy, numeracy, and subject tests.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Indonesian", "English", "History", "Economics", "Geography"],
           "https://snpmb.id/utbk-snbt"),
    _board("spm", "SPM", "Asia", "Malaysia",
           "Malaysian SPM style structured and essay questions.",
           ["Mathematics", "Additional Mathematics", "Physics", "Chemistry", "Biology", "Bahasa Melayu", "English", "History", "Economics"],
           "https://www.moe.gov.my/"),
    _board("stpm", "STPM", "Asia", "Malaysia",
           "Malaysian STPM pre-university style exam practice.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Pengajian Am", "Economics", "History"],
           "https://mpm.edu.my/"),
    _board("singapore-olevel", "Singapore O-Level", "Asia", "Singapore",
           "Singapore-Cambridge O-Level style structured questions.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "English", "History", "Geography", "Economics", "Chinese"],
           "https://www.seab.gov.sg/"),
    _board("singapore-alevel", "Singapore A-Level", "Asia", "Singapore",
           "Singapore-Cambridge A-Level style H1/H2 practice.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Economics", "History", "Geography", "English Literature", "Computing"],
           "https://www.seab.gov.sg/"),
    _board("hkdse", "HKDSE", "Asia", "Hong Kong",
           "Hong Kong Diploma of Secondary Education style papers.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "English", "Chinese", "History", "Economics", "Geography", "ICT"],
           "https://www.hkeaa.edu.hk/"),
    _board("gsat", "GSAT (Taiwan)", "Asia", "Taiwan",
           "Taiwan General Scholastic Ability Test style questions.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Chinese", "English", "History", "Geography"],
           "https://www.ceec.edu.tw/xmfile?page=1&xsmsid=0j052424829869345634"),
    _board("tcas", "TCAS / A-Level (Thailand)", "Asia", "Thailand",
           "Thai university admission exam style practice.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Thai", "English", "Social Studies"],
           "https://www.mytcas.com/"),
    _board("thpt", "THPT Quốc gia", "Asia", "Vietnam",
           "Vietnamese national high-school graduation exam style questions.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Literature", "English", "History", "Geography"],
           "https://moet.gov.vn/"),
    # ── Middle East & Africa ─────────────────────────────────────────────
    _board("waec", "WAEC WASSCE", "Africa", "West Africa",
           "West African Senior School Certificate Examination style questions.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "English", "Economics", "Government", "Geography", "Literature"],
           "https://waeconline.org.ng/"),
    _board("neco", "NECO SSCE", "Africa", "Nigeria",
           "Nigerian NECO senior secondary certificate style questions.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "English", "Economics", "Government", "Geography"],
           "https://www.neco.gov.ng/"),
    _board("nsc", "NSC (South Africa)", "Africa", "Matric",
           "South African National Senior Certificate style exam papers.",
           ["Mathematics", "Mathematical Literacy", "Physical Sciences", "Life Sciences", "English", "Afrikaans", "History", "Geography", "Accounting", "Economics"],
           "https://www.education.gov.za/Curriculum/NationalSeniorCertificate%28NSC%29Examinations/NSCPastExaminationpapers.aspx"),
    _board("thanaweya", "Thanaweya Amma", "Africa", "Egypt",
           "Egyptian general secondary certificate style exam questions.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Arabic", "English", "History", "Geography", "Philosophy"],
           "https://emis.gov.eg/"),
    _board("qudrat", "Qudrat / Tahsili", "Middle East", "Saudi Arabia",
           "Saudi general aptitude and achievement test style practice.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Arabic", "English"],
           "https://qiyas.sa/"),
    _board("bagrut", "Bagrut", "Middle East", "Israel",
           "Israeli matriculation exam style questions across subjects.",
           ["Mathematics", "Physics", "Chemistry", "Biology", "Hebrew", "English", "History", "Literature"],
           "https://www.gov.il/"),
    # ── International ────────────────────────────────────────────────────
    _board("ib", "IB Diploma", "International", "SL / HL",
           "Criterion-based practice for Internal Assessments, Paper 1/2/3 styles, and TOK thinking.",
           ["Mathematics", "Biology", "Chemistry", "Physics", "Economics", "English Literature", "History", "Geography", "Computer Science", "Psychology", "French", "Spanish", "Business Management"],
           "https://www.ibo.org/programmes/diploma-programme/assessment-and-exams/sample-exam-papers/"),
    _board("checkpoint", "Cambridge Checkpoint", "International", "Lower secondary",
           "Cambridge Lower Secondary Checkpoint style English, Maths, and Science practice.",
           ["Mathematics", "Science", "English", "Global Perspectives"],
           "https://www.cambridgeinternational.org/programmes-and-qualifications/cambridge-lower-secondary/"),
]

_BOARD_BY_ID = {board["id"]: board for board in EXAM_BOARDS}


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-") or "paper"


def serialize_board(board: dict[str, Any], *, include_years: bool = False) -> dict[str, Any]:
    payload = {
        "id": board["id"],
        "name": board["name"],
        "region": board["region"],
        "level": board["level"],
        "desc": board["desc"],
        "subjects": list(board["subjects"]),
        "pastPapersUrl": board["pastPapersUrl"],
    }
    if include_years:
        payload["years"] = list(board["years"])
    return payload


def list_boards(*, region: str = "", q: str = "") -> list[dict[str, Any]]:
    region_key = (region or "").strip().lower()
    query = (q or "").strip().lower()
    rows = []
    for board in EXAM_BOARDS:
        if region_key and region_key != "all" and board["region"].lower() != region_key:
            continue
        if query:
            haystack = " ".join(
                [board["name"], board["region"], board["level"], board["desc"], *board["subjects"]]
            ).lower()
            if query not in haystack:
                continue
        rows.append(serialize_board(board))
    return rows


def regions() -> list[str]:
    seen: list[str] = []
    for board in EXAM_BOARDS:
        if board["region"] not in seen:
            seen.append(board["region"])
    return seen


def all_past_papers() -> list[dict[str, Any]]:
    papers: list[dict[str, Any]] = []
    for board in EXAM_BOARDS:
        for year in board["years"]:
            for subject in board["subjects"]:
                papers.append(
                    {
                        "id": f"{board['id']}-{_slug(subject)}-{year}",
                        "boardId": board["id"],
                        "board": board["name"],
                        "region": board["region"],
                        "level": board["level"],
                        "subject": subject,
                        "year": int(year),
                        "title": f"{board['name']} · {subject} · {year}",
                        "url": board["pastPapersUrl"],
                        "official": True,
                    }
                )
    papers.sort(key=lambda row: (-row["year"], row["board"], row["subject"]))
    return papers


def query_past_papers(
    *,
    board: str = "",
    subject: str = "",
    year: str | int = "",
    region: str = "",
    q: str = "",
    limit: int = 60,
    offset: int = 0,
) -> dict[str, Any]:
    board_key = (board or "").strip().lower()
    subject_key = (subject or "").strip().lower()
    region_key = (region or "").strip().lower()
    query = (q or "").strip().lower()
    year_value: int | None = None
    if str(year or "").strip().isdigit():
        year_value = int(str(year).strip())

    all_rows = all_past_papers()
    filtered = []
    for row in all_rows:
        if board_key and board_key not in {row["boardId"].lower(), row["board"].lower()}:
            continue
        if subject_key and row["subject"].lower() != subject_key:
            continue
        if region_key and region_key != "all" and row["region"].lower() != region_key:
            continue
        if year_value is not None and row["year"] != year_value:
            continue
        if query:
            haystack = " ".join(
                [row["title"], row["board"], row["subject"], row["region"], row["level"], str(row["year"])]
            ).lower()
            if query not in haystack:
                continue
        filtered.append(row)

    safe_limit = max(1, min(int(limit or 60), 200))
    safe_offset = max(0, int(offset or 0))
    page = filtered[safe_offset : safe_offset + safe_limit]

    # Facets are derived from the full catalogue so filters stay usable after narrowing.
    boards_seen: dict[str, str] = {}
    subjects_seen: set[str] = set()
    years_seen: set[int] = set()
    for row in all_rows:
        boards_seen.setdefault(row["boardId"], row["board"])
        subjects_seen.add(row["subject"])
        years_seen.add(row["year"])

    return {
        "papers": page,
        "total": len(filtered),
        "limit": safe_limit,
        "offset": safe_offset,
        "hasMore": safe_offset + len(page) < len(filtered),
        "facets": {
            "boards": [{"id": key, "name": boards_seen[key]} for key in sorted(boards_seen, key=lambda k: boards_seen[k])],
            "subjects": sorted(subjects_seen),
            "years": sorted(years_seen, reverse=True),
            "regions": regions(),
        },
    }
