"""Builds a small PDF that exercises the converter's hard cases.

Used by the test suite (run with reportlab installed). Coordinates are given as
distances from the top of the page, which is easier to reason about here.
"""

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas


def build_fixture(path):
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)

    def y(top):
        return height - top

    def text(x, top, s, size=10, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, y(top), s)

    def marker(x, top, s):
        # Superscript footnote marker: small and raised, attached to the word before it.
        c.setFont("Helvetica", 6)
        c.drawString(x, y(top) + 4, s)

    # ---- Page 1 --------------------------------------------------------
    text(72, 40, "ACME Annual Report 2025", 8)  # running header, repeated on both pages
    text(72, 90, "Financial Summary", 20, "Helvetica-Bold")
    s1 = "Revenue grew strongly"
    text(72, 130, s1, 10)
    marker(72 + stringWidth(s1, "Helvetica", 10), 130, "1")
    text(72 + stringWidth(s1 + "1", "Helvetica", 10) + 1, 130,
         " across all regions, while costs", 10)
    s2 = "remained broadly flat year on year."
    text(72, 144, s2, 10)
    marker(72 + stringWidth(s2, "Helvetica", 10), 144, "2")

    # Ruled table: "Region" spans rows 0-1, "Revenue ($m)" spans columns 1-2.
    x = [72, 200, 300, 400]
    t = [180, 200, 220, 240, 260]
    c.setLineWidth(0.8)
    for top in t:
        if top == 200:  # no rule under the rowspan "Region" cell
            c.line(x[1], y(top), x[3], y(top))
        else:
            c.line(x[0], y(top), x[3], y(top))
    for xv in (x[0], x[1], x[3]):
        c.line(xv, y(t[0]), xv, y(t[-1]))
    c.line(x[2], y(t[1]), x[2], y(t[-1]))  # no vertical split under the colspan "Revenue"
    text(78, 204, "Region", 10, "Helvetica-Bold")
    text(230, 194, "Revenue ($m)", 10, "Helvetica-Bold")
    text(215, 216, "2024", 10)
    text(315, 216, "2025", 10)
    text(78, 236, "EMEA", 10)
    text(215, 236, "120", 10)
    text(315, 236, "130", 10)
    text(78, 256, "APAC", 10)
    text(215, 256, "88", 10)
    text(315, 256, "95", 10)

    # Borderless table with a two-line label and an empty cell.
    text(72, 330, "Segment", 10, "Helvetica-Bold")
    text(230, 330, "Q1", 10, "Helvetica-Bold")
    text(330, 330, "Q2", 10, "Helvetica-Bold")
    text(72, 350, "Online and", 10)
    text(72, 362, "stores", 10)
    text(230, 350, "42", 10)
    text(330, 350, "47", 10)
    text(72, 380, "Wholesale", 10)
    text(330, 380, "19", 10)

    # Footnotes block below a separator rule.
    c.setLineWidth(0.5)
    c.line(72, y(640), 200, y(640))
    text(72, 652, "1 Adjusted for currency effects.", 7)
    text(72, 662, "2 Excludes one-off restructuring", 7)
    text(72, 671, "costs of $4m.", 7)
    text(72, 800, "Page 1 of 2", 7)
    c.showPage()

    # ---- Page 2 --------------------------------------------------------
    text(72, 40, "ACME Annual Report 2025", 8)
    text(72, 90, "Outlook", 16, "Helvetica-Bold")
    text(72, 120, "Management expects growth to continue into the next", 10)
    text(72, 134, "financial year, subject to market conditions.", 10)
    s3 = "Guidance remains unchanged at 4.2%"
    text(72, 160, s3, 10)
    marker(72 + stringWidth(s3, "Helvetica", 10), 160, "1")
    text(72 + stringWidth(s3 + "1", "Helvetica", 10) + 1, 160, " for the period.", 10)
    text(72, 800, "Page 2 of 2", 7)
    c.setLineWidth(0.5)
    c.line(72, y(700), 200, y(700))
    text(72, 712, "1 Preliminary, unaudited.", 7)
    c.showPage()
    c.save()


def build_offset_header_fixture(path):
    """Borderless table whose headers are offset from their numbers, a footnote
    marker inside a table cell, and a bulleted list that must not become a table."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 80, "Segment results by half-year", 12, "Helvetica-Bold")
    text(72, 100, "The table below summarises results for each segment in the period.", 9.5)
    cols = [72, 250, 330, 420]
    text(cols[1] + 10, 150, "H1 2025", 9.5, "Helvetica-Bold")
    text(cols[2] + 10, 150, "H1 2026", 9.5, "Helvetica-Bold")
    text(cols[3] + 10, 150, "Change", 9.5, "Helvetica-Bold")
    rows = [("Retail", "1,204", "1,311", "+8.9%"), ("Online", "96", "140", "+45.8%")]
    top = 170
    for label, a, b, ch in rows:
        text(cols[0], top, label)
        text(cols[1] + 70 - stringWidth(a, "Helvetica", 9.5), top, a)
        text(cols[2] + 70 - stringWidth(b, "Helvetica", 9.5), top, b)
        text(cols[3] + 10, top, ch)
        top += 16
    text(72, 230, "Bullet list", 9.5, "Helvetica-Bold")
    text(72, 246, "\u2022", 9.5)
    text(90, 246, "Satisfaction rose by four points overall.", 9.5)
    text(72, 262, "\u2022", 9.5)
    text(90, 262, "Response rates were higher in every office.", 9.5)
    c.showPage()
    c.save()


def build_two_column_fixture(path):
    """Two columns of prose under a full-width heading, then a single-column page."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height
    left_x, right_x = 72, 320
    lorem = (
        "The survey covered twelve regional offices and asked staff to rate each "
        "service on a five point scale, with results weighted by grade and region."
    ).split()

    def para(x, top, words, per_line=5):
        for i in range(0, len(words), per_line):
            c.setFont("Helvetica", 9.5)
            c.drawString(x, H - (top + (i // per_line) * 13), " ".join(words[i:i + per_line]))
        return top + ((len(words) - 1) // per_line + 1) * 13

    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, H - 80, "Methodology")
    # Left column first, then right, both under the same band.
    para(left_x, 110, ("LEFT " + " ".join(lorem)).split() * 2)
    para(right_x, 110, ("RIGHT " + " ".join(lorem)).split() * 2)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(72, H - 330, "Results in brief")
    para(left_x, 350, ("LEFT " + " ".join(lorem)).split())
    para(right_x, 350, ("RIGHT " + " ".join(lorem)).split())
    c.showPage()
    c.save()


def build_toc_and_headers_fixture(path):
    """Contents page, then body pages whose running header alternates by page side."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=10, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    # Page 1: contents with dot leaders, then a body paragraph that must survive.
    text(72, 90, "Contents", 18, "Helvetica-Bold")
    entries = ["Introduction", "Classes", "Skills", "Feats", "Spells"]
    for i, e in enumerate(entries):
        top = 120 + i * 18
        text(72, top, e)
        text(72 + stringWidth(e, "Helvetica", 10) + 8, top, "." * 60)
        text(480, top, str(i * 7 + 3))
    text(72, 300, "Methodology notes that are real content and must stay in the output.")
    text(72, 800, "7", 8)
    c.showPage()

    # Pages 2-5: running header alternates between two strings by page side,
    # and page numbers sit in the footer.
    for n in range(2, 6):
        header = "Epic Level" if n % 2 == 0 else "Handbook"
        text(72 if n % 2 == 0 else 300, 40, header, 8)
        text(72, 90, f"Section {n}", 14, "Helvetica-Bold")
        text(72, 120, "This paragraph is ordinary running text in the body of the document.")
        text(300, 800, str(n), 8)
        c.showPage()
    c.save()


def build_split_table_fixture(path):
    """Two columns; the left intro line overhangs into the gutter, and each column
    holds a table with wrapped labels and shaded section rows."""
    from reportlab.lib import colors

    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)

    def y(top):
        return height - top

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, y(top), s)

    # Left column is x 72-300, right column is x 330-540; the gutter is 300-330.
    text(72, 90, "Actions in Combat", 14, "Helvetica-Bold")
    intro = "The following table summarizes acts that can be undertaken"  # overhangs the gutter
    text(72, 110, intro, 9)
    text(72, 122, "during combat and whether they provoke attacks.", 9)
    text(330, 110, "Right column text sits beside the table.", 9)

    def shaded_table(x0, top, rows):
        for i, (label, value) in enumerate(rows):
            t = top + i * 12
            if label.startswith("§"):
                c.setFillColor(colors.HexColor("#DDDDDD"))
                c.rect(x0, y(t + 9), 210, 11, stroke=0, fill=1)
                c.setFillColor(colors.black)
                text(x0 + 2, t, label[1:], 9, "Helvetica-Bold")
            else:
                text(x0 + 2, t, label, 9)
                text(x0 + 160, t, value, 9)

    left = [
        ("§Standard Action", ""),
        ("Command", "No 84"),
        ("Cast touch spell (1 round", "Yes 126"),
        ("casting time) and touch one target", ""),
        ("Attack (melee)", "No 16"),
        ("§Full-Round Action", ""),
        ("Withdraw", "No 94"),
    ]
    right = [
        ("§Move Action", ""),
        ("Sheathe weapon", "Yes —"),
        ("Make dying friend stable", "Yes 73"),
        ("§Swift Action", ""),
        ("Cast quickened spell", "No 125"),
    ]
    shaded_table(72, 150, left)
    shaded_table(330, 150, right)
    c.showPage()
    c.save()


def build_section_table_fixture(path):
    """A section-headed reference table split across two columns and two pages,
    with a bare page number at the foot of each page and numbered notes at the end."""
    from reportlab.lib.pagesizes import A4 as PAGE

    _, height = PAGE
    c = canvas.Canvas(str(path), pagesize=PAGE)

    def y(top):
        return height - top

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, y(top), s)

    def marker(x, top, s, after):
        c.setFont("Helvetica", 5.25)
        c.drawString(x + stringWidth(after, "Helvetica", 9), y(top) + 4, s)

    # ---- Page 1: left column, then right column --------------------------
    text(72, 90, "Combat Actions", 12, "Helvetica-Bold")
    text(72, 110, "Standard Action", 9, "Helvetica-Bold")
    text(220, 110, "AoO", 9, "Helvetica-Bold")
    text(250, 110, "Page", 9, "Helvetica-Bold")
    text(72, 122, "Activate magic item")
    text(84, 134, "Command")
    text(220, 134, "No")
    text(250, 134, "84")
    text(72, 146, "Cast touch spell (1 round")
    text(80, 158, "casting time) and touch one target")
    text(220, 158, "Yes")
    text(250, 158, "126")
    text(72, 170, "Attack (melee)")
    marker(72, 170, "1", "Attack (melee)")
    text(220, 170, "No")
    text(250, 170, "16")
    text(72, 182, "Move Action", 9, "Helvetica-Bold")
    text(220, 182, "AoO", 9, "Helvetica-Bold")
    text(250, 182, "Page", 9, "Helvetica-Bold")
    text(72, 194, "Light torch")
    text(220, 194, "Yes")
    text(250, 194, "—")

    text(330, 110, "Move Action", 9, "Helvetica-Bold")
    text(478, 110, "AoO", 9, "Helvetica-Bold")
    text(508, 110, "Page", 9, "Helvetica-Bold")
    text(330, 122, "Sheathe weapon")
    text(478, 122, "Yes")
    text(508, 122, "—")
    text(330, 134, "Spur mount")
    text(478, 134, "No")
    text(508, 134, "89")
    text(300, 800, "1", 9)  # running page number
    c.showPage()

    # ---- Page 2: left column table, numbered notes below ------------------
    text(72, 90, "Full-Round Action", 9, "Helvetica-Bold")
    text(220, 90, "AoO", 9, "Helvetica-Bold")
    text(250, 90, "Page", 9, "Helvetica-Bold")
    text(72, 102, "Withdraw")
    marker(72, 102, "2", "Withdraw")
    text(220, 102, "No")
    text(250, 102, "94")
    text(72, 600, "1 This note explains the column")
    text(81, 612, "and wraps onto a second line.")
    text(72, 624, "2 Second note text.")
    text(300, 800, "2", 9)
    c.showPage()
    c.save()


def build_stat_matrix_fixture(path):
    """A stat-style table: bold column headers across one line, bold row labels
    that end in a colon (some with two words), values in one column each."""
    from reportlab.lib.pagesizes import A4 as PAGE

    _, height = PAGE
    c = canvas.Canvas(str(path), pagesize=PAGE)

    def text(x, top, s, font="Helvetica", size=9):
        c.setFont(font, size)
        c.drawString(x, height - top, s)

    text(72, 90, "Animated Object", "Helvetica-Bold", 12)
    text(110, 110, "Animated Object, Tiny", "Helvetica-Bold")
    text(230, 110, "Animated Object, Small", "Helvetica-Bold")
    text(390, 110, "Animated Object, Medium", "Helvetica-Bold")
    rows = [
        ("Hit Dice:", "1/2 d10 (2 hp)", "1d10+10 (15 hp)", "2d10+20 (31 hp)"),
        ("Base Attack/Grapple:", "+0/–9", "+0/–4", "+1/+2"),
        ("Attack:", "Slam +1 melee", "Slam +1 melee", "Slam +2 melee"),
        ("Challenge Rating:", "1/2", "1", "2"),
    ]
    top = 124
    for label, *vals in rows:
        text(72, top, label, "Helvetica-Bold")
        for x, v in zip((110, 230, 390), vals):
            text(x, top, v)
        top += 12
    c.showPage()
    c.save()


def build_duplicate_footnote_fixture(path):
    """One page where a zone footnote and two table notes all print the marker "1".

    Each table's note must stay attached to its own table, and the body claim
    must resolve to the footnote-block note at the foot of the page, even
    though every printed marker is identical.
    """
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    def marker(x, top, after):
        c.setFont("Helvetica", 6)
        c.drawString(x + stringWidth(after, "Helvetica", 9), H - top + 4, "1")

    def table(top, first_label, second_label, note):
        text(72, top, "Item", 9, "Helvetica-Bold")
        text(260, top, "Value", 9, "Helvetica-Bold")
        text(72, top + 16, first_label)
        marker(72, top + 16, first_label)
        text(260, top + 16, "10")
        text(72, top + 32, second_label)
        text(260, top + 32, "12")
        text(72, top + 46, note, 7)

    table(100, "Alpha", "Gamma", "1 Alpha table note.")
    table(190, "Beta", "Delta", "1 Beta table note.")

    # A body claim citing the footnote block at the foot of the page.
    text(72, 300, "Body claim")
    marker(72, 300, "Body claim")
    text(72 + stringWidth("Body claim1", "Helvetica", 9) + 1, 300, " needs a cited source here")
    text(72, 700, "1 Zone note for the body claim.", 7)
    c.showPage()
    c.save()


def build_two_section_tables_fixture(path):
    """Two independent section-headed tables whose notes both print the marker "1"."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    def marker(x, top, after):
        c.setFont("Helvetica", 5.25)
        c.drawString(x + stringWidth(after, "Helvetica", 9), H - top + 4, "1")

    # Left column: one sectioned table, one row, one note.
    text(72, 110, "Standard Action", 9, "Helvetica-Bold")
    text(220, 110, "AoO", 9, "Helvetica-Bold")
    text(250, 110, "Page", 9, "Helvetica-Bold")
    text(72, 122, "Attack (melee)")
    marker(72, 122, "Attack (melee)")
    text(220, 122, "No")
    text(250, 122, "16")
    text(72, 140, "1 Left table note.")

    # Right column: a second, independent table that reuses the same marker.
    text(330, 110, "Move Action", 9, "Helvetica-Bold")
    text(478, 110, "AoO", 9, "Helvetica-Bold")
    text(508, 110, "Page", 9, "Helvetica-Bold")
    text(330, 122, "Withdraw")
    marker(330, 122, "Withdraw")
    text(478, 122, "No")
    text(508, 122, "94")
    text(330, 140, "1 Right table note.")
    c.showPage()
    c.save()


def build_book_paragraph_fixture(path):
    """Book-style prose: subheadings sit left of the body margin, and each
    paragraph's first line is indented (Monster Manual typography).

    The wrapped lines of a paragraph must join into one paragraph even though
    the heading starts further left than any body line.
    """
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(61, 90, "Combat", 14, "Helvetica-Bold")
    para1 = [
        "The elder arrowhawk circles high above",
        "the cliffs and watches for prey below",
        "with eyes that miss very little indeed.",
    ]
    para2 = [
        "It dives only when the wind is right",
        "and the sun is behind its wings, so",
        "its shadow never betrays the attack.",
    ]
    for para, first_top in ((para1, 114), (para2, 164)):
        for i, line in enumerate(para):
            # First line indented (drop-cap style); the rest flush at the margin.
            text(81 if i == 0 else 72, first_top + i * 11, line)
    c.showPage()
    c.save()


def build_two_column_contents_fixture(path):
    """A contents page laid out in two columns, entries with dot leaders."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=10, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 90, "Contents", 18, "Helvetica-Bold")
    left = ["Introduction", "Classes", "Skills", "Feats", "Spells"]
    right = ["Helpless Defenders", "Interlude", "Incorporeality", "Influence", "Initiative"]
    for i, (a, b) in enumerate(zip(left, right)):
        top = 120 + i * 18
        text(72, top, a)
        text(72 + stringWidth(a, "Helvetica", 10) + 8, top, "." * 40)
        text(285, top, str(i * 7 + 3))
        text(320, top, b)
        text(320 + stringWidth(b, "Helvetica", 10) + 8, top, "." * 30)
        text(530, top, str(i * 7 + 40))
    text(72, 300, "Methodology notes are real content.")
    text(72, 312, "They must stay in the output here.")
    c.showPage()
    c.save()


def build_folio_fixture(path):
    """A folio (page number) sharing its visual line with the last body line."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    lines = [
        "The last page of the chapter gathers",
        "every thread of the argument into a",
        "single careful summary of the findings.",
    ]
    for i, line in enumerate(lines):
        text(72, 748 + i * 11, line)
    text(36, 770, "20", 8)  # folio in the bottom margin, on the last line's baseline
    c.showPage()
    c.save()


def build_sidebar_fixture(path):
    """Prose wrapping beside a floated sidebar whose lines share baselines."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    main = [
        "Main text flows around the",
        "box and keeps its own",
        "sentences together here for",
        "the reader of this page.",
    ]
    for i, line in enumerate(main):
        text(72, 120 + i * 12, line)
        if i == 0:
            text(350, 120, "Designer Notes", 9.5, "Helvetica-Bold")
        else:
            text(350, 120 + i * 12, f"\u2022 Side point {i} stays apart")
    # Full-width lines below the box: the page has no usable column gutter.
    text(72, 190, "After the box the text resumes at full width and runs")
    text(72, 202, "on to the end of the page without any interruption.")
    c.showPage()
    c.save()


def build_cross_column_fixture(path):
    """A paragraph that continues from the left column into the right one."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 80, "Methods", 16, "Helvetica-Bold")
    left = [
        "The survey covered twelve regional",
        "offices and asked staff to rate",
        "each service on a five point scale",
    ]
    right = [
        "with results weighted by grade and",
        "region in the final published tables.",
    ]
    for i, line in enumerate(left):
        text(72, 110 + i * 13, line)
    for i, line in enumerate(right):
        text(330, 110 + i * 13, line)
    # A new paragraph in the right column: capitalised and indented.
    text(340, 150, "Results in brief were also")
    text(330, 163, "shared with every office.")
    c.showPage()
    c.save()


def build_image_only_fixture(path):
    """A page with drawn shapes but no text layer, like a scanned document."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    # Filled blocks standing in for scanned page content; no text is drawn.
    for i in range(6):
        c.rect(72, height - 140 - i * 40, 420, 18, stroke=0, fill=1)
    c.showPage()
    c.save()


def build_stat_block_fixture(path):
    """A label:value stat block in one column: a bold title line, then bold
    'Label:' lines whose values follow on the same line, with a bare page number."""
    from reportlab.lib.pagesizes import A4 as PAGE

    _, height = PAGE
    c = canvas.Canvas(str(path), pagesize=PAGE)

    def text(x, top, s, font="Helvetica", size=9):
        c.setFont(font, size)
        c.drawString(x, height - top, s)

    text(72, 110, "Large Magical Beast", "Helvetica-Bold")
    text(72, 122, "Hit Dice:", "Helvetica-Bold")
    text(118, 122, "3d10+12 (28 hp)")
    text(72, 134, "Initiative:", "Helvetica-Bold")
    text(141, 134, "+0")
    text(72, 146, "Speed:", "Helvetica-Bold")
    text(112, 146, "30 ft. (6 squares), burrow 20 ft.")
    text(300, 780, "14", "Helvetica", 9)
    c.showPage()
    c.save()


def build_three_column_contents_fixture(path):
    """A contents page in three tight columns (no detectable gutter), so the
    heading shares a line with the neighbouring columns' first entries."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    cols = [40, 222, 404]
    names = ["Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta", "Eta", "Theta", "Iota"]
    text(cols[0], 60, "Contents", 16, "Helvetica-Bold")
    for r in range(9):
        for k, x in enumerate(cols):
            name = f"{names[(r * 3 + k) % len(names)]} Entry"
            text(x, 60 + r * 14, f"{name} . . . . . {10 + r * 3 + k}")
    c.showPage()
    text(72, 90, "Real Opening Chapter", 18, "Helvetica-Bold")
    text(72, 120, "This opening chapter is genuine content that follows")
    text(72, 132, "the contents page and must survive conversion intact.")
    c.showPage()
    c.save()


def build_index_continuation_fixture(path):
    """An index whose entries run off page 1 and finish at the top of page 2,
    followed by real content. The second page carries no heading."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 60, "Index", 16, "Helvetica-Bold")
    for r in range(45):
        text(72, 84 + r * 14, f"Topic number {r} . . . . . {30 + r}")
    c.showPage()
    for r in range(4):
        text(72, 60 + r * 14, f"Zebra topic {r} . . . . . {90 + r}")
    text(72, 140, "Afterword Heading", 18, "Helvetica-Bold")
    text(72, 170, "This afterword is genuine content that follows the")
    text(72, 182, "index and must survive conversion fully intact here.")
    c.showPage()
    c.save()


def build_justified_stat_fixture(path):
    """A 3.0-style stat block whose Attacks/Damage lines carry wide justified
    gaps at the same x, mimicking the two-segment rows of epic monsters."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 90, "ATROPAL", 14, "Helvetica-Bold")
    text(72, 112, "Hit Dice:", font="Helvetica-Bold")
    text(125, 112, "66d12 (429 hp)")
    text(72, 126, "Attacks:", font="Helvetica-Bold")
    text(122, 126, "2 touches +49 melee;")
    text(330, 126, "eye ray +30 ranged")
    text(72, 140, "Damage:", font="Helvetica-Bold")
    text(125, 140, "Touch 2d6 Con drain/19-20,")
    text(330, 140, "eye ray negative level")
    text(72, 154, "Saves:", font="Helvetica-Bold")
    text(112, 154, "Fort +22, Ref +26, Will +43")
    c.showPage()
    c.save()


def build_shaded_table_fixture(path):
    """A borderless class table whose alternate rows are shaded with filled
    rectangles (the Epic Level Handbook style), with no drawn rules."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 80, "TABLE 1: THE EPIC TEST", 10, "Helvetica-Bold")
    text(72, 98, "Level", font="Helvetica-Bold")
    text(150, 98, "Special", font="Helvetica-Bold")
    for r in range(6):
        top = 112 + r * 16
        if r % 2 == 0:  # shaded band behind alternate rows
            c.setFillGray(0.85)
            c.rect(70, H - top - 11, 190, 13, stroke=0, fill=1)
            c.setFillGray(0)
        text(72, top, f"{21 + r}{('st', 'nd', 'rd', 'th', 'th', 'th')[r]}")
        text(150, top, "Bonus feat" if r in (2, 5) else "—")
    text(72, 230, "Prose after the table stays prose and is not a row.")
    c.showPage()
    c.save()


def build_wrapped_label_fixture(path):
    """Stat rows whose bold labels wrap before the colon, plus an all-bold
    title line that must stay separate from the label below it."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    def label_value(x, top, label, value):
        text(x, top, label, font="Helvetica-Bold")
        text(x + stringWidth(label, "Helvetica-Bold", 9) + 4, top, value)

    text(72, 80, "Large Magical Beast", font="Helvetica-Bold")
    label_value(72, 94, "Hit Dice:", "3d10+12 (28 hp)")
    text(72, 112, "Skill Points at Each", font="Helvetica-Bold")
    label_value(72, 124, "Additional Level:", "2 + Int modifier")
    text(72, 142, "Turn or Rebuke Un-", font="Helvetica-Bold")
    label_value(72, 154, "dead:", "Use the class level for the check")
    c.showPage()
    c.save()


def build_bottom_table_footnote_fixture(path):
    """A small-type numeric table in the footnote zone, plus one real note.

    Class tables set in small type at the foot of a page have rows that
    begin with digits ("0 — — — Inspire competence"); they are table rows,
    not footnote definitions, and must not be moved to the end of the
    document as footnotes. A digit-led cell midway across the column
    ("1 Feat, ...") is not a footnote either: notes begin at the margin.
    The genuine note ("1 Genuine note...") must still be collected.
    """
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=10, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 90, "Bards cast spells according to the table below, which is")
    text(72, 104, "set in small type at the foot of this page for reference.")

    def cell(x, top, s):
        text(x, top, s, size=7.5)

    cell(72, 560, "0")
    cell(150, 560, "—")
    cell(220, 560, "—")
    cell(290, 560, "—")
    cell(360, 560, "Inspire competence")
    cell(72, 576, "1")
    cell(150, 576, "0")
    cell(220, 576, "—")
    cell(290, 576, "—")
    cell(360, 576, "Inspire courage")
    cell(72, 592, "2")
    cell(150, 592, "1")
    cell(220, 592, "0")
    cell(290, 592, "—")
    cell(360, 592, "Suggestion")
    cell(360, 624, "1 Feat, improved grab")
    text(72, 700, "1 Genuine note for the table above.", size=7)
    c.showPage()
    c.save()


def _strip_page(c, H, strips, start, x_cols=(72, 250, 428), size=8.3):
    """Draw snaking roll-table strips: ``strips[j]`` lists entry names, numbered
    from ``start + sum(len(s) for s in strips[:j])``."""

    def text(x, top, s, fsize=size, font="Helvetica"):
        c.setFont(font, fsize)
        c.drawString(x, H - top, s)

    for j, names in enumerate(strips):
        x = x_cols[j]
        text(x, 168, "d%")
        text(x + 21, 168, "Feature/Furnishing")
        first = start + sum(len(s) for s in strips[:j])
        for i, name in enumerate(names):
            top = 186 + i * 11
            text(x, top, f"{first + i:02d}")
            text(x + 21, top, name)


def build_strip_gate_fixture(path, strips, start=1):
    """A roll table that fails one of the strip-reader's plausibility gates.

    ``strips`` is a list of per-strip entry-name lists; the gates under test
    are: fewer than 16 entries in total, a sequence not starting at 0 or 1,
    and a single strip (no snake). Such a table must stay plain text.
    """
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=10, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 80, "Random furnishings for the dungeon are listed")
    text(72, 94, "in the table below, ready for the game master.")
    _strip_page(c, H, strips, start, x_cols=(72, 250, 428)[:len(strips)])
    text(72, 310, "After the table, the text continues with")
    text(72, 324, "notes on how to use the furnishings.")
    c.showPage()
    c.save()


def build_strip_table_short_fixture(path):
    """Two strips of 7 and 8 entries: the whole table holds 15 entries, one
    short of the 16-entry minimum, so it must not be read as a table."""
    names = ["Alcove", "Altar", "Arch", "Arrow slit", "Balcony", "Barrel", "Bed"]
    names2 = ["Bench", "Bookcase", "Brazier", "Cage", "Caldron", "Carpet", "Carving", "Casket"]
    build_strip_gate_fixture(path, [names, names2])


def build_strip_table_start2_fixture(path):
    """Two strips of eight entries whose sequence starts at 2, not 0 or 1:
    the strip reader's anchor gate must leave it as plain text."""
    names = ["Alcove", "Altar", "Arch", "Arrow slit", "Balcony", "Barrel", "Bed", "Bench"]
    names2 = ["Bookcase", "Brazier", "Cage", "Caldron", "Carpet", "Carving", "Casket", "Catwalk"]
    build_strip_gate_fixture(path, [names, names2], start=2)


def build_strip_single_fixture(path):
    """A single strip of 16 entries: with no second strip to snake into, the
    chain gate must leave it as plain text."""
    names = ["Alcove", "Altar", "Arch", "Arrow slit", "Balcony", "Barrel", "Bed", "Bench",
             "Bookcase", "Brazier", "Cage", "Caldron", "Carpet", "Carving", "Casket", "Catwalk"]
    build_strip_gate_fixture(path, [names])


def _stat_matrix_page(c, height, headers, rows=None, top=110):
    """One stat-matrix page: bold column headers, bold 'Label:' rows, values.

    One value column is drawn per header, from the row's values in order.
    """

    def text(x, top_, s, font="Helvetica", size=9):
        c.setFont(font, size)
        c.drawString(x, height - top_, s)

    if rows is None:
        rows = [
            ("Hit Dice:", "1/2 d10 (2 hp)", "1d10+10 (15 hp)", "2d10+20 (31 hp)"),
            ("Base Attack/Grapple:", "+0/–9", "+0/–4", "+1/+2"),
            ("Attack:", "Slam +1 melee", "Slam +1 melee", "Slam +2 melee"),
            ("Challenge Rating:", "1/2", "1", "2"),
        ]
    xs = (110, 230, 390)[:len(headers)]
    for x, h in zip(xs, headers):
        text(x, top, h, "Helvetica-Bold")
    row_top = top + 14
    for label, *vals in rows:
        text(72, row_top, label, "Helvetica-Bold")
        for x, v in zip(xs, vals):
            text(x, row_top, v)
        row_top += 12


def build_two_matrix_tables_fixture(path):
    """Two stat-matrix tables with the same header family and the same bold
    row labels, but on pages 1 and 3 (page 2 holds unrelated prose).

    Identical label sets recur across a monster book, so the reader must not
    merge tables that are not adjacent: each page keeps its own table.
    """
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    _stat_matrix_page(c, height, ("Animated Object, Tiny", "Animated Object, Small"))
    c.showPage()
    c.setFont("Helvetica", 9.5)
    c.drawString(72, height - 110, "An unrelated page of prose sits between the two tables, so")
    c.drawString(72, height - 124, "the two stat tables are more than one page apart.")
    c.showPage()
    _stat_matrix_page(c, height, ("Animated Object, Large", "Animated Object, Huge"))
    c.showPage()
    c.save()


def build_matrix_continuation_fixture(path):
    """One stat matrix whose columns continue onto the next page: page 1 has
    the Tiny and Small blocks, page 2 repeats the labels and adds the Medium
    block at the same position. The two chunks are adjacent, so they merge
    into one table with a column per header."""
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    _stat_matrix_page(c, height, ("Animated Object, Tiny", "Animated Object, Small"))
    c.showPage()
    medium_rows = [
        ("Hit Dice:", "4d10+40 (62 hp)"),
        ("Base Attack/Grapple:", "+4/+13"),
        ("Attack:", "Slam +8 melee"),
        ("Challenge Rating:", "4"),
    ]
    _stat_matrix_page(c, height, ("Animated Object, Medium",), rows=medium_rows)
    c.showPage()
    c.save()


def build_unicode_superscript_fixture(path):
    """A section-headed table whose footnote marker is printed as a superscript
    digit glyph ("¹") at body size, plus its "¹"-prefixed note.

    A full-size Unicode superscript is its own marker: it must become a [^1]
    reference even though it was never flagged as small raised text.
    """
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 90, "The table below lists the combat actions a character can take,")
    text(72, 104, "the page each rule appears on, and notes below the table.")
    text(72, 130, "Standard Action", 9, "Helvetica-Bold")
    text(220, 130, "AoO", 9, "Helvetica-Bold")
    text(250, 130, "Page", 9, "Helvetica-Bold")
    label = "Attack (melee)"
    text(72, 142, label)
    # The marker: a body-size superscript digit glyph, raised like the small
    # markers are (the raise keeps it a separate extracted word) but set at
    # full size, so only the glyph itself marks it as a footnote reference.
    c.setFont("Helvetica", 9)
    c.drawString(72 + stringWidth(label, "Helvetica", 9), H - 142 + 4, "\u00b9")
    text(220, 142, "No")
    text(250, 142, "16")
    text(72, 700, "\u00b9 This note explains the marker.", 7)
    c.showPage()
    c.save()


def build_strip_table_fixture(path):
    """Roll tables whose entries snake down narrow strips across the page.

    Page 1: "Table 9-9" — 24 entries in three strips of eight, one entry
    name wrapped onto the next line. Page 2: "Table 9-10" — 16 priced
    entries in two strips, each with a right-aligned market price. Read as
    flowing text the strips interleave; a normal table reader finds no
    shared alignment in them.
    """
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=10, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    def rtext(x, top, s, size=8.3):
        c.setFont("Helvetica", size)
        c.drawRightString(x, H - top, s)

    # ---- Page 1 ---------------------------------------------------------
    text(72, 80, "Random furnishings for the dungeon are listed")
    text(72, 94, "in the table below, ready for the game master.")
    text(72, 140, "Table 9\u20139: Minor Features and Furnishings", 10.4, "Helvetica-Bold")
    strips1 = [
        ["Alcove", "Altar", "Arch", "Arrow slit", "Balcony", "Barrel", "Bed", "Bench"],
        ["Bookcase", "Brazier", "Cage", "Caldron", "Carpet", "Carving", "Casket", "Catwalk"],
        ["Chair", "Chandelier", "Charcoal bin", "Chasm", "Chest", "Chest of drawers",
         "Chute", "Workbench"],
    ]
    for x in (72, 250, 428):
        text(x, 168, "d%", 8.3, "Helvetica-Bold")
        text(x + 21, 168, "Feature/Furnishing", 8.3, "Helvetica-Bold")
    for j, names in enumerate(strips1):
        x = (72, 250, 428)[j]
        for i, name in enumerate(names):
            top = 186 + i * 11 + (11 if (j == 0 and i >= 4) else 0)
            text(x, top, f"{j * 8 + i + 1:02d}", 8.3)
            text(x + 21, top, name, 8.3)
            if j == 0 and i == 3:
                text(x + 21, top + 11, "hole (ceiling)", 8.3)
    text(72, 310, "After the table, the text continues with")
    text(72, 324, "notes on how to use the furnishings.")
    c.showPage()

    # ---- Page 2 ---------------------------------------------------------
    text(72, 80, "Random minor wondrous items are priced")
    text(72, 94, "in the table below for the game master.")
    text(72, 140, "Table 9\u201310: Minor Wondrous Items", 10.4, "Helvetica-Bold")
    items = [
        ("Quaal's feather token, anchor", "50 gp"),
        ("Universal solvent", "50 gp"),
        ("Elixir of love", "150 gp"),
        ("Unguent of timelessness", "150 gp"),
        ("Dust of tracelessness", "250 gp"),
        ("Elixir of hiding", "250 gp"),
        ("Bag of tricks, gray", "900 gp"),
        ("Bracers of armor +1", "1,000 gp"),
        ("Bag of tricks, rust", "3,000 gp"),
        ("Bead of force", "3,000 gp"),
        ("Chime of opening", "3,000 gp"),
        ("Horseshoes of speed", "3,000 gp"),
        ("Rope of climbing", "3,000 gp"),
        ("Dust of disappearance", "3,500 gp"),
        ("Lens of detection", "3,500 gp"),
        ("Vestment, druid's", "3,750 gp"),
    ]
    for x, _pright, mkt in ((72, 270, 215), (330, 560, 473)):
        text(x, 168, "d%", 8.3, "Helvetica-Bold")
        text(x + 21, 168, "Item", 8.3, "Helvetica-Bold")
        text(mkt, 168, "Market Price", 8.3, "Helvetica-Bold")
    for k, (name, price) in enumerate(items):
        x, pright = (72, 270) if k < 8 else (330, 560)
        top = 186 + (k % 8) * 11
        text(x, top, f"{k + 1:02d}", 8.3)
        text(x + 21, top, name, 8.3)
        rtext(pright, top, price, 8.3)
    text(72, 310, "After the table, the text continues with")
    text(72, 324, "notes on how to use the items.")
    c.showPage()
    c.save()


def build_small_note_fixture(path):
    """Notes set only slightly smaller than the body text (8.8pt on 9.5pt,
    the Book of Exalted Deeds footnote style).

    The 8.8pt note must still be collected as a footnote definition; a line
    at full body size in the same zone must stay prose.
    """
    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 90, "The body text runs at nine and a half points throughout the")
    text(72, 104, "page, and the notes below sit only slightly smaller.")
    text(72, 750, "1 This note is set at eight point eight and is collected.", size=8.8)
    text(72, 764, "2 Full body size digits here stay prose, not footnotes.")
    c.showPage()
    c.save()


def build_glued_marker_fixture(path):
    """A note whose marker is glued to its first word ("*New spell described…"),
    the Book of Exalted Deeds spell-glossary style.

    Symbol and superscript-digit markers glued to the word still open a
    definition; an ASCII digit glued to a letter ("2nd") never does.
    """
    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    s = "body claim"
    text(72, 90, s)
    c.setFont("Helvetica", 6)
    c.drawString(72 + stringWidth(s, "Helvetica", 9.5), H - 90 + 4, "*")
    text(72 + stringWidth(s + "*", "Helvetica", 9.5) + 1, 90, " needs a cited source here")
    text(72, 104, "The 2nd level of the dungeon is dark and full of 1.5 mile walks.")
    text(72, 750, "*New spell described in Chapter 6 of this book.", size=8.8)
    c.showPage()
    c.save()


def build_decorative_folio_fixture(path):
    """A folio set in a much larger size than the body, sharing the last
    body line's baseline (the Rules Compendium prints a 22.5pt folio at
    0.87 of the page height).

    The oversized folio is still a page number and is dropped; a body-sized
    bare number on the same line is content and stays.
    """
    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 90, "The chapter body fills the page and ends with this line,")
    text(72, 104, "which continues down near the very bottom margin here.")
    text(72, 731, "and the last prose line sits beside the big decorative folio")
    # The oversized decorative folio, far right of the prose on the same
    # baseline: its glyph top reaches ~0.86 of the page height, like the
    # Rules Compendium's folios.
    c.setFont("Helvetica", 22.5)
    c.drawString(540, H - 742, "30")
    # A body-sized bare number on the same line is content.
    text(380, 731, "2003", size=9.5)
    c.showPage()
    c.save()


def build_front_matter_fixture(path) -> None:
    """A cover banner page, a credits/legal page, then real prose.

    The reader wants title/credit/legal pages gone; the prose page proves the
    rule does not swallow content that mentions similar words.
    """
    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    # Page 1: the web-banner cover, two short lines and nothing else.
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, H - 120, "PLAY MORE")
    c.setFont("Helvetica-Bold", 20)
    c.drawString(72, H - 160, "Free Roleplaying Accessory")

    # Page 2: credits set letter-spaced, plus the legal/address block.
    def spaced_label(y, label, name):
        c.setFont("Helvetica-Bold", 9)
        c.drawString(72, H - y, " ".join(label))
        c.setFont("Helvetica", 9)
        c.drawString(200, H - y, name)

    c.showPage()
    spaced_label(120, list("DESIGN"), "Andy Collins")
    spaced_label(140, list("EDITORS"), "Julia Martin, John Doe")
    spaced_label(160, list("ADDITIONALDESIGN"), "Skip Williams")
    c.setFont("Helvetica", 8)
    c.drawString(72, H - 700, "\u00a9 2003 Wizards of the Coast, Inc. All rights reserved.")
    c.drawString(72, H - 712, "P.O. Box 707, Renton WA 98057. Visit our website at www.example.com")

    # Page 3: content. It mentions editors and a copyright in passing and must stay.
    c.showPage()
    c.setFont("Helvetica", 9.5)
    c.drawString(72, H - 100, "The editor of the gazette records every beast in the archive.")
    c.drawString(72, H - 115, "Entries older than a copyright year are moved to the vault below.")
    c.drawString(72, H - 130, "Fees for the archive are listed in the table on the next page.")
    c.save()


def build_range_row_fixture(path) -> None:
    """An affiliation-style table row that starts with a score range.

    Rows like "30 or higher Pool of the Endless: ..." share the page bottom
    with real notes and start with what looks like a marker; the digit belongs
    to the range, so the row must stay prose while the real note is collected.
    """
    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height
    # Two long body-size lines first, so the page's body-size vote lands on
    # 9.5 and the 9.0 rows below count as "small".
    c.setFont("Helvetica", 9.5)
    c.drawString(
        72, H - 396, "The affiliation table below lists the titles and the "
        "benefits that a character earns for service."
    )
    c.drawString(
        72, H - 410, "The score ranges in its first column are the thresholds "
        "that the character has to reach and hold."
    )
    c.setFont("Helvetica", 9.0)  # small: zone-collector eligible
    c.drawString(72, H - 432, "23 or 29 Pool of Influence: +8 circumstance bonus.")
    c.drawString(72, H - 446, "30 or higher Pool of the Endless: Gain detect magic at will.")
    c.drawString(72, H - 460, "1 This note is real and must be collected.")
    c.save()


def build_roll_table_fixture(path) -> None:
    """A d20-style hook table (zero-padded entries) beside a real note.

    The roll rows start with what looks like markers and sit in the footnote
    zone; as a run they are a printed table ("01 …", "02 …" …), so they must
    stay prose in place while the genuine note ("1 Real note …") is collected.
    """
    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height
    # Body-size lines so the page's size vote lands on 9.5.
    c.setFont("Helvetica", 9.5)
    c.drawString(
        72, H - 396, "The hooks table below gives the Game Master a ready set "
        "of adventure seeds for the district."
    )
    c.drawString(
        72, H - 410, "Each entry is indexed by a d20 roll so it can be picked "
        "at the table without preparation."
    )
    c.setFont("Helvetica", 9.0)
    c.drawString(72, H - 432, "d% Hook")
    for i, hook in enumerate(
        (
            "Talk your way out of a bargain with a kolyarut.",
            "Become leader of a thieves' guild.",
            "Negotiate peace between a town and a tribe.",
        )
    ):
        c.drawString(72, H - 448 - 12 * i, f"0{i + 1} {hook}")
    c.drawString(72, H - 500, "1 This note is real and must be collected.")
    c.save()


def build_fused_gutter_fixture(path) -> None:
    """A digit-indexed table fused with left-hand text on shared baselines
    (a Cityscape-style interlude table).

    Every fused line leaves a wide gap before the right-hand stream, but
    the left fragment ends in a digit (a DC value), which the sidebar
    margin splitter's digit guard refuses to cut; only a virtual gutter
    cuts the streams apart, and the right stream then reads as an indexed
    table in its own pass.
    """
    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 80, "INTERLUDE: A RESEARCH EFFORT", 13, "Helvetica-Bold")
    text(72, 104, "Sometimes PCs have esoteric questions they cannot answer")
    text(72, 118, "themselves, so they hire a sage and pay for the research.")

    # Fused baselines: a knowledge-topic rundown on the left (each fragment
    # ends in a DC digit), the real table on the right.
    left = [
        "Arcana lore 10",
        "History lore 10",
        "Nature lore 20",
        "Local lore 20",
        "Religion lore 30",
        "Geometry lore 30",
        "Dungeoneering 40",
        "Geography lore 40",
        "Nobility lore 50",
        "Planes lore 50",
        "Engineering 60",
        "Architecture 60",
    ]
    for i, s in enumerate(left):
        text(72, 160 + i * 11, s)
    text(370, 160, "DC")
    text(398, 160, "Result")
    verbs = ["Knows", "Tells", "Names", "Lists", "Sings"]
    for i, roll in enumerate(["10", "20", "30", "40", "50"]):
        text(370, 171 + i * 22, f"{roll} {verbs[i]} lorem ipsum")
        text(383, 171 + i * 22 + 11, "dolor")
    text(72, 420, "Full-width prose resumes below the tables and runs to the")
    text(72, 434, "bottom of the page without any interference at all.")
    c.showPage()
    c.save()


def build_domain_list_fixture(path) -> None:
    """A two-column page whose right column runs a numbered spell list under
    a short caption, beside a left column of ordinary entries (Complete
    Divine's domain spell lists).

    The entries share baselines with the left column, so no line opens with
    its number before the columns are split; each entry's bold name ends in
    a colon, and each wrap hangs indented under its entry but off the prose
    column's x. The list must read as numbered paragraphs - one per entry,
    each wrap rejoined - never as an indexed table or one run-on paragraph.
    """
    from reportlab.pdfbase.pdfmetrics import stringWidth

    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def entry(x, top, name, rest, size=9):
        c.setFont("Helvetica-Bold", size)
        c.drawString(x, H - top, name)
        c.setFont("Helvetica", size)
        c.drawString(x + stringWidth(name, "Helvetica-Bold", size) + 2.5, H - top, rest)

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    entry(72, 160, "Visage of the Deity:", "As lesser visage of the deity,")
    text(81, 172, "but you become celestial or fiendish.")
    entry(72, 184, "Zealot Pact:", "You automatically gain combat bonuses")
    text(81, 196, "when you attack someone of opposite alignment.")

    text(335, 148, "Glory Domain Spells")
    entry(335, 160, "1 Tree Stride:", "Step from one tree to a distant tree.")
    entry(335, 172, "2 Wind Walk:", "You and your allies turn vaporous and")
    text(365, 184, "travel fast.")
    entry(335, 196, "3 Bless:", "Allies gain +1 attack and +1 on saves.")
    c.showPage()
    c.save()


def build_baseline_folio_fixture(path) -> None:
    """A body-sized folio sharing the last body line's baseline far right
    (Monster Manual IV prints its page number on the final text line's
    baseline, beside a border glyph, where the bottom-edge test never sees
    it as a lone line).
    """
    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 90, "The scroll lists every item the vault keeps in its deep")
    text(72, 104, "archive cells, and the last line sits near the bottom of")
    text(72, 740, "the page beside the printed folio number and the rule")
    # The folio, same baseline as the body line above, far right.
    text(560, 740, "1")
    c.showPage()
    c.save()


def build_tight_roll_fixture(path) -> None:
    """A d% roll table in a text column, beside a second prose column (the
    Magic Item Compendium's level tables).

    Every row puts its page-and-item cell at one fixed x; range rows leave
    a gutter-width gap after the roll value, single-value rows a wider
    one, and the widest rolls leave less than a word-space's worth of
    gutter - which is what keeps the virtual-corridor probe from cutting
    the item column off into a phantom second stream. The segment count
    still varies row to row (1 or 2), so the majority rule must pick the
    count most rows share, and the trailing tight row must survive the
    block flush.
    """
    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    # Left column: prose, caption, the roll table, prose.
    text(72, 90, "The wonders listed here come from many distant vaults and")
    text(72, 102, "collections, and each is described in full on the page cited")
    text(72, 114, "beside its entry. Roll on the table to find one at random.")
    text(72, 132, "20th-Level Wonders", 9.5, "Helvetica-Bold")
    text(72, 146, "d%")
    text(108, 146, "Page Item Name")
    rows = [
        ("01-03", "D244 Staff of earth and stone"),
        ("04-05", "M154 Cognizance crystal, 17 points"),
        ("15", "D268 Well of many worlds"),
        ("16-19", "D261 Manual of bodily health +3"),
        ("43", "D247 Apparatus of Kwalish"),
        ("84-100", "M282 +7 weapon"),
        ("44-47", "D261 Mantle of spell resistance"),
        ("95-100", "M282 +10 armor"),
    ]
    top = 158
    for roll, rest in rows:
        text(72, top, roll)
        text(108, top, rest)
        top += 11
    text(72, top + 5, "The table is read from top to bottom, and the wonder")
    text(72, top + 17, "named is the one the party finds in the vault.")

    # Right column: ordinary prose, so the page has a real gutter.
    for i, s in enumerate([
        "Far away from the vaults, the sages of the coastal cities",
        "trade in smaller wonders: rings of swimming, cloaks of",
        "many pockets, and lanterns that burn without oil. Their",
        "shops keep ledgers of every item they have sold, and the",
        "ledgers name the buyer, the price, and the day of the",
        "sale, which makes them a treasure in their own right.",
    ]):
        text(330, 90 + i * 12, s)
    c.showPage()
    c.save()

def build_label_block_fixture(path) -> None:
    """A headerless label:value block (a single creature's stat block).

    Every row opens with a bold colon-ended label, so the first column is a
    label column and no row is a header. GFM would print "Hit Dice:" as the
    table's header; the reader must render it headerless instead.
    """
    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 80, "GLAISTIG", 12, "Helvetica-Bold")
    text(72, 94, "Medium Fey")
    text(72, 112, "The glaistig is a fey creature of the river banks, cruel and curious.")
    rows = [
        ("Hit Dice:", "6d6+12 (33 hp)"),
        ("Initiative:", "+1"),
        ("Speed:", "30 ft. (6 squares), swim 50 ft."),
        ("Armor Class:", "15 (+1 Dex, +4 natural), touch 11, flat-footed 14"),
        ("Base Attack/Grapple:", "+3/+4"),
        ("Attack:", "Claw +4 melee (1d6+1)"),
        ("Full Attack:", "2 claws +4 melee (1d6+1)"),
        ("Special Attacks:", "Blood drain"),
        ("Special Qualities:", "Darkvision 60 ft., water symbiosis"),
        ("Saves:", "Fort +5, Ref +5, Will +7"),
        ("Resistance:", "cold 10"),
        ("Skills:", "Hide +9, Listen +10, Move Silently +9, Swim +12"),
        ("Abilities:", "Str 13, Dex 12, Con 14, Int 14, Wis 13, Cha 16"),
        ("Challenge Rating:", "5"),
        ("Treasure:", "standard"),
        ("Alignment:", "Always neutral evil"),
    ]
    for i, (label, value) in enumerate(rows):
        top = 140 + i * 13
        text(72, top, label, 9.5, "Helvetica-Bold")
        text(190, top, value)
    tail = 140 + len(rows) * 13
    text(72, tail + 24, "Below the block, ordinary prose continues as a paragraph")
    text(72, tail + 38, "of its own, well clear of the table's last row.")
    c.showPage()
    c.save()

def build_class_grid_fixture(path) -> None:
    """A wide class table with a caption and a two-line bold header (ToB-style).

    The header's column names wrap over two bold lines, and the table's tail
    columns leave a word-free band down the page: without the corridor's grid
    guard that band cuts one table into two, and without the header fold the
    column names read as a header row plus a body row.
    """
    _width, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.0, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 70, "Crusaders train until the flash of divine inspiration becomes habit, and", 9.5)
    text(72, 82, "the order keeps its records in a ledger running the width of the page,", 9.5)
    text(72, 94, "so the page carries no clean column gutter for the layout to trust below.", 9.5)
    # Caption, printed bold like the book's.
    text(72, 100, "Table 1-1: The Crusader", 9, "Helvetica-Bold")
    text(330, 100, "Hit Die: d10", 9, "Helvetica-Bold")
    cols = {
        "level": 72, "bab": 120, "fort": 180, "ref": 210, "will": 240,
        "special": 280, "known": 380, "readied": 430, "stances": 480,
    }
    text(cols["bab"], 113, "Base", 9, "Helvetica-Bold")
    text(cols["fort"], 113, "Fort", 9, "Helvetica-Bold")
    text(cols["ref"], 113, "Ref", 9, "Helvetica-Bold")
    text(cols["will"], 113, "Will", 9, "Helvetica-Bold")
    text(cols["known"], 113, "Maneuvers", 9, "Helvetica-Bold")
    text(cols["readied"], 113, "Maneuvers", 9, "Helvetica-Bold")
    text(cols["stances"], 113, "Stances", 9, "Helvetica-Bold")
    for key, word in (
        ("level", "Level"), ("bab", "Attack"), ("fort", "Save"), ("ref", "Save"),
        ("will", "Save"), ("special", "Special"), ("known", "Known"),
        ("readied", "Readied"), ("stances", "Known"),
    ):
        text(cols[key], 123, word, 9, "Helvetica-Bold")
    text(cols["bab"] + 30, 123, "Bonus", 9, "Helvetica-Bold")
    data = [
        ("1st", "+1", "+2", "+0", "+0", "Furious counterstrike", "5", "5 (2)", "1"),
        ("2nd", "+2", "+3", "+0", "+0", "Indomitable soul", "5", "5 (2)", "2"),
        ("3rd", "+3", "+3", "+1", "+1", "Zealous surge", "6", "5 (2)", "2"),
        ("4th", "+4", "+4", "+1", "+1", "Steely resolve 10", "6", "5 (2)", "2"),
        ("5th", "+5", "+4", "+1", "+1", "-", "7", "5 (2)", "2"),
        ("6th", "+6/+1", "+5", "+2", "+2", "Smite 1/day", "7", "5 (2)", "2"),
        ("7th", "+7/+2", "+5", "+2", "+2", "-", "8", "5 (2)", "2"),
        ("8th", "+8/+3", "+6", "+2", "+2", "Steely resolve 15", "8", "6 (3)", "3"),
    ]
    for i, row in enumerate(data):
        top = 136 + i * 12
        for key, value in zip(
            ("level", "bab", "fort", "ref", "will", "special", "known", "readied", "stances"), row
        ):
            text(cols[key], top, value, 9)
    tail = 136 + len(data) * 12 + 20
    text(72, tail, "After the table, the section continues in prose across the whole width of")
    text(72, tail + 12, "the page, which must stay out of the table above it entirely.")
    c.showPage()
    c.save()


def build_footer_table_fixture(path):
    """A borderless table whose last rows run into the folio band (PHB p22).

    The printed numbers 21/22/23 sit alone in their column, 30pt from the text
    beside them, in the bottom tenth of the page: exactly what the page-number
    knockout looks for. A real folio shares the page, in the outer margin.
    """
    _, height = A4
    c = canvas.Canvas(str(path), pagesize=A4)
    H = height

    def text(x, top, s, size=9.5, font="Helvetica"):
        c.setFont(font, size)
        c.drawString(x, H - top, s)

    text(72, 660, "Advancing in level grants the benefits summarised below.", 9.5)
    rows = [
        ("15th", "105,000", "18"),
        ("16th", "120,000", "19"),
        ("17th", "136,000", "20"),
        ("18th", "153,000", "21"),
        ("19th", "171,000", "22"),
        ("20th", "190,000", "23"),
    ]
    for i, (lvl, xp, ranks) in enumerate(rows):
        top = 730 + i * 10.2
        text(72, top, lvl, 8)
        text(150, top, xp, 8)
        text(320, top, ranks, 8)
    text(36, 812, "30", 8)  # the folio: alone, in the outer margin
    c.showPage()
    c.save()

