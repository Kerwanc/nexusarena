"""Builds docs/NexusArena_Report.docx (requires python-docx)."""

from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "NexusArena_Report.docx"
DARK, GREY, LIGHT = "202020", RGBColor(0x55, 0x55, 0x55), "EEEEEE"
FONT = "Aptos"

doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Inches(8.5), Inches(11)
sec.left_margin = sec.right_margin = Inches(0.72)
sec.top_margin = sec.bottom_margin = Inches(0.62)

st = doc.styles["Normal"]
st.font.name, st.font.size = FONT, Pt(10.5)
st.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
st.paragraph_format.space_after = Pt(6)
st.paragraph_format.line_spacing = 1.1
for name, size, before in (("Title", 28, 0), ("Heading 1", 15, 14), ("Heading 2", 12, 10)):
    s = doc.styles[name]
    s.font.name, s.font.size, s.font.bold = FONT, Pt(size), True
    s.font.color.rgb = RGBColor(0x20, 0x20, 0x20)
    rf = s.element.rPr.find(qn("w:rFonts"))
    for a in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if rf is not None and rf.get(qn(a)):
            del rf.attrib[qn(a)]
    s.element.rPr.rFonts.set(qn("w:ascii"), FONT)
    s.element.rPr.rFonts.set(qn("w:hAnsi"), FONT)
    s.paragraph_format.space_before, s.paragraph_format.space_after = Pt(before), Pt(4)
    s.paragraph_format.keep_with_next = True


def shade(el, fill):
    pr = el.get_or_add_tcPr() if hasattr(el, "get_or_add_tcPr") else el.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    pr.append(shd)


def para(text="", bold=False, size=None, color=None, align=None, italic=False):
    p = doc.add_paragraph()
    if text:
        r = p.add_run(text)
        r.bold, r.italic = bold, italic
        if size:
            r.font.size = Pt(size)
        if color:
            r.font.color.rgb = color
    if align:
        p.alignment = align
    return p


def rich(parts):
    """parts: list of str or (str, 'b'|'c') for bold / inline code."""
    p = doc.add_paragraph()
    for part in parts:
        if isinstance(part, str):
            p.add_run(part)
        else:
            r = p.add_run(part[0])
            if part[1] == "b":
                r.bold = True
            else:
                r.font.name = "Courier New"
                r.font.size = Pt(9.5)
    return p


def code(text):
    lines = text.strip("\n").split("\n")
    for i, line in enumerate(lines):
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.space_before = Pt(4) if i == 0 else Pt(0)
        pf.space_after = Pt(6) if i == len(lines) - 1 else Pt(0)
        pf.line_spacing = 1.0
        pf.left_indent = Inches(0.1)
        pf.keep_with_next = i < len(lines) - 1
        shade(p._p, "F4F4F4")
        r = p.add_run(line if line else " ")
        r.font.name, r.font.size = "Courier New", Pt(8)
        r._element.rPr.rFonts.set(qn("w:hAnsi"), "Courier New")


def table(headers, rows, widths):
    t = doc.add_table(rows=1, cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.style = "Table Grid"
    t.autofit = False
    for i, h in enumerate(headers):
        c = t.rows[0].cells[i]
        c.text = ""
        r = c.paragraphs[0].add_run(h)
        r.bold, r.font.size = True, Pt(9.5)
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        shade(c._tc, DARK)
    for n, row in enumerate(rows):
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            r = cells[i].paragraphs[0].add_run(v)
            r.font.size = Pt(9.5)
            if i == 0:
                r.bold = True
            if n % 2 == 0:
                shade(cells[i]._tc, LIGHT)
    for row in t.rows:
        for i, w in enumerate(widths):
            row.cells[i].width = Inches(w)
            for p in row.cells[i].paragraphs:
                p.paragraph_format.space_after = Pt(1)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def field(run, instr):
    for tag, txt in (("begin", None), (None, instr), ("end", None)):
        if tag:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), tag)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = txt
        run._r.append(el)


# header / footer
hp = sec.header.paragraphs[0]
hr = hp.add_run("DATABASE SYSTEMS | TEAM TASTY_CROUSTY")
hr.font.size, hr.font.color.rgb = Pt(8.5), GREY
hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
fp = sec.footer.paragraphs[0]
fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
fr = fp.add_run("NexusArena Final Project Report – ")
fr.font.size, fr.font.color.rgb = Pt(8.5), GREY
pr = fp.add_run()
pr.font.size = Pt(8.5)
field(pr, "PAGE")

# ---------------------------------------------------------------- title
para("TEAM PROJECT REPORT", bold=True, size=10, color=GREY)
doc.add_paragraph("NexusArena", style="Title")
para("A universal sports & esports tournament management database (MariaDB + Flask)", size=12, color=GREY)

doc.add_heading("Executive summary", 1)
doc.add_paragraph(
    "We built NexusArena as a relational database that organizes, schedules, certifies and analyzes multi-tier "
    "tournaments for physical sports and esports alike. In the current version an organizer can define disciplines "
    "and venues, register teams, generate round-robin, single-elimination and double-elimination brackets from "
    "seeding, and assign qualified officials; team managers maintain dated rosters, transfers and lineups; referees "
    "record segments, events and per-player metrics and certify results; spectators and analysts browse brackets, "
    "standings and leaderboards. The business rules live in the database itself: triggers prevent double booking, "
    "make certified results immutable and write every earlier change to an audit log. A Flask web application using "
    "raw parameterized SQL sits on top of the schema."
)

doc.add_heading("Project purpose and scope", 1)
doc.add_paragraph(
    "We chose a tournament engine because it naturally exercises every topic of the course: entity-relationship "
    "modelling with specialization, weak entities and aggregation, normalization, declarative and procedural "
    "constraints, views, stored procedures and analytical SQL. The model is discipline-agnostic: basketball quarters, "
    "volleyball sets and Valorant maps are all rows of the same weak entity, and the winner is derived according to a "
    "per-discipline scoring rule. The demo data covers three physical sports, two esports, 34 teams, 260 players and "
    "six tournaments."
)

doc.add_heading("Course requirement snapshot", 1)
table(
    ["Requirement", "Evidence in current code", "Assessment"],
    [
        [
            "Generalization / specialization",
            "discipline → physical_sport | esport_game; venue → physical_arena | "
            "virtual_server; player → athlete | esport_player (shared PK/FK)",
            "Implemented, disjoint enforced by FK",
        ],
        ["Weak entity", "match_segment, PK = (match_id, segment_number)", "Implemented"],
        ["Aggregation", "Officials, lineups and events attach to the Match aggregate", "Implemented"],
        ["3NF / BCNF", "Functional dependencies documented per table", "All operational tables in BCNF"],
        [
            "Integrity",
            "Venue / team / player / official double booking, certification lock, audit log",
            "Implemented in triggers, tested",
        ],
        ["Tournament formats", "Round robin, single elim (byes), double elim, multi-stage", "Implemented in SQL"],
    ],
    [1.55, 3.85, 1.6],
)

# ---------------------------------------------------------------- 1
doc.add_heading("1. Architecture and data model", 1)
doc.add_paragraph(
    "We organized the project into SQL scripts that are loaded in order, a Flask application split by user role, "
    "and a test suite. All rules that protect the data are written once, in the database, so the web application, "
    "phpMyAdmin or a raw SQL client are subject to exactly the same checks."
)
table(
    ["Component", "Responsibility"],
    [
        ["sql/01_schema.sql", "39 InnoDB tables, primary/foreign keys, UNIQUE and CHECK constraints"],
        ["sql/02_constraints_triggers.sql", "65 triggers: booking rules, certification lock, typing, audit log"],
        ["sql/03_views.sql", "Derived scores, standings, rosters, player totals, prize awards, utilization"],
        ["sql/04_procedures.sql", "Bracket generation, certification and advancement, finalization, reports"],
        ["sql/05_seed.sql / 06_demo_queries.sql", "Generated demo data; 20 commented analytical queries"],
        ["app/ (Flask)", "public, analytics, admin, manager and referee blueprints over app/db.py"],
        ["tests/ (pytest)", "Constraint, procedure and route tests on a throwaway database"],
    ],
    [2.4, 4.6],
)
doc.add_heading("Specialization with shared keys", 2)
doc.add_paragraph(
    "Each supertype stores a discriminator kind and exposes UNIQUE(id, kind). Every subtype table reuses the "
    "supertype key and stores a constant kind checked by a CHECK constraint, then references (id, kind). A "
    "basketball discipline can therefore never receive an esport_game row: the foreign key fails, without any trigger."
)
code("""
CREATE TABLE discipline (
    discipline_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name          VARCHAR(60)  NOT NULL,
    kind          VARCHAR(10)  NOT NULL,
    scoring_mode  VARCHAR(12)  NOT NULL,          -- POINTS_SUM | SEGMENTS_WON
    CONSTRAINT pk_discipline PRIMARY KEY (discipline_id),
    CONSTRAINT uq_discipline_kind UNIQUE (discipline_id, kind),
    CONSTRAINT ck_discipline_kind CHECK (kind IN ('PHYSICAL', 'ESPORT')));

CREATE TABLE esport_game (
    discipline_id INT UNSIGNED NOT NULL,
    kind          VARCHAR(10)  NOT NULL DEFAULT 'ESPORT',
    publisher     VARCHAR(80)  NOT NULL,
    CONSTRAINT pk_esport_game PRIMARY KEY (discipline_id),
    CONSTRAINT ck_esport_game_kind CHECK (kind = 'ESPORT'),
    CONSTRAINT fk_esport_game_discipline FOREIGN KEY (discipline_id, kind)
        REFERENCES discipline (discipline_id, kind));
""")
doc.add_heading("Weak entity and aggregation", 2)
doc.add_paragraph(
    "A quarter, set or map has no identity outside its match, so match_segment is identified by its owner key plus "
    "the partial key segment_number. The match table is called tournament_match because MATCH is a reserved word. "
    "Together with its two match_participant slots it forms the Match aggregate, to which official_assignment, "
    "match_lineup and match_event are attached. Statistics reference the lineup, so a value can only exist for a "
    "player who actually played."
)
code("""
CREATE TABLE match_segment (
    match_id       INT UNSIGNED     NOT NULL,
    segment_number TINYINT UNSIGNED NOT NULL,      -- partial key
    label          VARCHAR(40)      NOT NULL,      -- 'Q3', 'Set 2', 'Ascent'
    CONSTRAINT pk_match_segment PRIMARY KEY (match_id, segment_number),
    CONSTRAINT fk_match_segment_match FOREIGN KEY (match_id)
        REFERENCES tournament_match (match_id));

CREATE TABLE player_match_stat (
    match_id INT UNSIGNED, person_id INT UNSIGNED, metric_id INT UNSIGNED,
    value    DECIMAL(12,3) NOT NULL,
    CONSTRAINT pk_player_match_stat PRIMARY KEY (match_id, person_id, metric_id),
    CONSTRAINT fk_pms_lineup FOREIGN KEY (match_id, person_id)
        REFERENCES match_lineup (match_id, person_id));
""")
doc.add_heading("Normalization", 2)
doc.add_paragraph(
    "Every operational table is in BCNF: each determinant is a candidate key. We deliberately avoided redundancy that "
    "would have been convenient: the match score is never stored but derived from segment scores in v_match_score; "
    "the discipline is not copied into player_match_stat (it follows match → stage → tournament → discipline); jersey "
    "number and position depend on the contract, not on the player, so they live on contract_athlete and keep their "
    "history after a transfer."
)

# ---------------------------------------------------------------- 2
doc.add_heading("2. Integrity rules and certification", 1)
doc.add_paragraph(
    "Rules that a CHECK or a foreign key cannot express are written as triggers that raise SQLSTATE 45000 with a "
    "stable code (NX001 to NX080). Booking checks use half-open intervals [start, end) and lock the venue row so that "
    "two concurrent transactions cannot both pass the overlap test."
)
table(
    ["Rule", "Mechanism", "Code"],
    [
        [
            "Venue / team / player / official double booking",
            "BEFORE INSERT/UPDATE triggers, re-checked on reschedule",
            "NX001, NX012, NX010, NX011",
        ],
        ["Venue suitability", "Arena for physical sports, matching surface, opening hours", "NX002–NX004"],
        ["Certified result immutable", "BEFORE UPDATE/DELETE on the match and all child tables", "NX020"],
        ["Metric belongs to the discipline, typed", "Trigger on player_match_stat", "NX030, NX031"],
        ["Temporal rosters", "One active contract per discipline, jersey unique per period", "NX041, NX043"],
    ],
    [2.3, 3.4, 1.3],
)
code("""
-- NX001: half-open interval overlap [start, end) at the same venue
SELECT venue_id INTO v_lock FROM venue WHERE venue_id = p_venue_id FOR UPDATE;
SELECT m.match_id INTO v_conflict
  FROM tournament_match m
 WHERE m.venue_id = p_venue_id AND m.match_id <> IFNULL(p_match_id, 0)
   AND m.status <> 'CANCELLED'
   AND m.scheduled_start < p_end AND m.scheduled_end > p_start
 LIMIT 1;
IF v_conflict IS NOT NULL THEN
    SET v_msg = CONCAT('NX001 Venue double-booked: overlaps match #', v_conflict);
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_msg;
END IF;
""")
doc.add_heading("Certification lock and audit log", 2)
doc.add_paragraph(
    "Every child table of a match calls a small helper before any insert, update or delete. Once the referee has "
    "certified the match, the helper rejects the change. Before that point, AFTER triggers write a JSON snapshot of the "
    "old and new values, together with the application user id that Flask publishes in the session variable "
    "@app_user_id. The audit log itself is append-only. Foreign keys use RESTRICT on purpose, because InnoDB cascades "
    "do not fire triggers and would silently bypass both rules."
)
code("""
CREATE PROCEDURE nx_assert_match_open(IN p_match_id INT UNSIGNED)
BEGIN
    DECLARE v_status VARCHAR(10);
    SELECT status INTO v_status FROM tournament_match WHERE match_id = p_match_id;
    IF v_status = 'CERTIFIED' THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'NX020 Match result is certified and can no longer be modified';
    END IF;
END;

CREATE TRIGGER trg_score_au AFTER UPDATE ON segment_score FOR EACH ROW
    INSERT INTO audit_log (table_name, row_key, match_id, action, old_data, new_data, changed_by, db_user)
    VALUES ('segment_score', CONCAT(NEW.match_id, '/', NEW.segment_number, '/', NEW.slot), NEW.match_id,
            'UPDATE', JSON_OBJECT('points', OLD.points), JSON_OBJECT('points', NEW.points),
            @app_user_id, USER());
""")

# ---------------------------------------------------------------- 3
doc.add_heading("3. Tournament engine", 1)
doc.add_paragraph(
    "sp_generate_bracket reads the stage format and the seeds and creates every match with its schedule and bracket "
    "wiring (winner_to_match_id / loser_to_match_id and target slot). Round robin uses the circle method with a bye for "
    "odd team counts. Single elimination pads the field to a power of two using the standard seeding order (1 v 8, "
    "4 v 5, 2 v 7, 3 v 6) and places top seeds with byes directly in round two. Double elimination builds an upper "
    "bracket, a lower bracket in which upper-bracket losers drop in reversed order, and a grand final. A scheduling "
    "helper moves each match to the next slot that respects arena opening hours and existing bookings, so generated "
    "brackets never violate the booking triggers."
)
doc.add_paragraph(
    "Scores are derived: for POINTS_SUM disciplines (basketball, football) points are added over segments, for "
    "SEGMENTS_WON disciplines (volleyball, Rocket League, Valorant) won segments are counted. sp_certify_match computes "
    "the winner from this view, or accepts a forfeit, locks the match and advances both teams."
)
code("""
SELECT MAX(CASE WHEN slot = 1 THEN score END), MAX(CASE WHEN slot = 2 THEN score END),
       MAX(CASE WHEN slot = 1 THEN team_id END), MAX(CASE WHEN slot = 2 THEN team_id END)
  INTO v_s1, v_s2, v_t1, v_t2
  FROM v_match_score WHERE match_id = p_match;
...
UPDATE tournament_match
   SET status = 'CERTIFIED', winner_slot = v_winner, outcome = v_outcome,
       certified_by = p_official, certified_at = NOW()
 WHERE match_id = p_match;
IF v_wto IS NOT NULL THEN          -- advance the winner through the bracket
    UPDATE match_participant SET team_id = IF(v_winner = 1, v_t1, v_t2)
     WHERE match_id = v_wto AND slot = v_wslot;
END IF;
""")
# ---------------------------------------------------------------- 4
doc.add_heading("4. Application layer", 1)
doc.add_paragraph(
    "The Flask application uses no ORM. Every statement goes through app/db.py with %s placeholders, so values are "
    "always sent as parameters. Database rule violations are translated into readable flash messages, which means a "
    "referee who tries to correct a certified score sees the NX020 message produced by the trigger."
)
code("""
def _run(sql: str, params: Any = None):
    cur = get_db().cursor()
    try:
        cur.execute(sql, params)
    except (pymysql.err.OperationalError, pymysql.err.IntegrityError,
            pymysql.err.DataError) as exc:
        cur.close()
        raise translate_error(exc) from exc     # SIGNAL NXnnn -> RuleViolation
    return cur
""")
table(
    ["Role", "Main functions"],
    [
        [
            "Admin / Organizer",
            "Disciplines and metrics, venues, tournaments, seeding, bracket generation, officials, "
            "prizes, users, audit log",
        ],
        ["Team manager", "Roster at any date, sign or create players, end contracts, transfers, lineups"],
        ["Referee / Match admin", "Record segments, scores, events and statistics; certify or declare a forfeit"],
        ["Spectator / Analyst", "Brackets, standings, leaderboards, head-to-head, rosters, venue utilization"],
    ],
    [1.8, 5.2],
)
doc.add_paragraph(
    "Passwords are hashed with werkzeug, every form is protected against CSRF with Flask-WTF, and a role_required "
    "decorator enforces access per blueprint; managers only reach the teams of their own clubs."
)
shot = ROOT / "docs" / "screenshots" / "02_double_elimination.jpg"
if shot.exists():
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(shot), width=Inches(4.2))
    para(
        "Figure 1 – Generated double-elimination bracket (Valorant Masters Nexus)",
        size=9,
        color=GREY,
        align=WD_ALIGN_PARAGRAPH.CENTER,
        italic=True,
    )

doc.add_heading("Analytical queries", 2)
doc.add_paragraph(
    "sql/06_demo_queries.sql contains 20 commented queries: head-to-head records, top scorers per discipline with "
    "window functions, roster at a given date, transfer history, venue utilization, upsets, pending certifications, "
    "the audit trail of a match, relational division and a recursive CTE that follows a team's path through the bracket."
)
# ---------------------------------------------------------------- 5
doc.add_heading("5. Build instructions and verification", 1)
doc.add_paragraph(
    "The whole stack (MariaDB 10.11, the application and phpMyAdmin) starts with one Docker Compose command; on first "
    "start the database is built from sql/01 to 05. The same scripts can be imported in XAMPP through phpMyAdmin."
)
code("""
cp .env.example .env              # set secret key and database passwords
docker compose up -d --build      # app :5000, phpMyAdmin :8080, MariaDB :3307
.venv/bin/pytest -q               # 103 tests on a throwaway database
.venv/bin/ruff check .            # lint and format checks
docker compose down -v            # reset everything
""")
doc.add_heading("Testing", 2)
doc.add_paragraph(
    "The pytest suite builds nexusarena_test from the SQL scripts. Constraint and procedure tests run inside "
    "transactions that are rolled back. They check that double booking, edits to certified results and metrics from "
    "the wrong discipline are all rejected, along with contract, subtype and venue rules, the structure of every "
    "bracket format, advancement and finalization. Route tests cover rendering, login, the access-control matrix, CSRF "
    "and the referee, admin and manager flows. On a clean database all 103 tests pass, and all SQL scripts load and "
    "give identical results on both MariaDB 10.11 and MySQL 8.4."
)

# ---------------------------------------------------------------- 6
doc.add_heading("6. Team & Conclusion", 1)
doc.add_heading("Team members", 2)
table(
    ["Student ID", "Member"],
    [
        ["12264661", "Milo Kowalska"],
        ["12264776", "Kerwan Calvier"],
        ["12264778", "Konogan Pineau"],
        ["12264779", "Quentin Gerard"],
        ["12264796", "Theotime Collier"],
    ],
    [1.6, 3.0],
)
doc.add_heading("Conclusion", 1)
doc.add_paragraph(
    "We built NexusArena to apply the core concepts of the database course to a system people can actually use. The "
    "schema models specialization, a weak entity and aggregation explicitly, stays in BCNF, and enforces its own "
    "integrity: double booking is impossible, certified results cannot change, and every earlier correction is "
    "audited. Brackets for three formats are generated and advanced entirely in SQL. A natural next step would be a "
    "grand-final bracket reset for double elimination and time-zone-aware scheduling, since venues already store "
    "their time zone."
)
doc.add_heading("Sources", 2)
doc.add_paragraph("Project repository, hosted on GitHub: https://github.com/Kerwanc/nexusarena")
doc.add_paragraph("Project proposal submitted for the Database course.")

OUT.parent.mkdir(parents=True, exist_ok=True)
doc.save(OUT)
print("wrote", OUT)
