"""Builds the document-reading board's page set: ``items.json`` and the rendered pages in ``pages/``.

Three sources:

- **OmniDocBench** (Apache-2.0, opendatalab): 40 English pages, stratified by ``data_source``,
  picked by a fixed rule from a pinned revision. Its reference is built from the page's layout
  annotations in reading order. The page image is fetched (and checked against its pinned sha256)
  at run time, never committed.
- **CORD v2** (CC-BY-4.0, NAVER Clova): 12 real phone photos of Indonesian receipts from the
  test split of a pinned revision, picked by hand for the ways a phone photo goes wrong (below).
  The reference is built from CORD's word annotations at run time; the photo is fetched (inside
  the split's parquet, checked against its sha256) and never committed.
- **EvalRank pages** (Apache-2.0): 11 pages rendered here with Pillow from the text below, so the
  reference and the key fields are known exactly: receipts (flat scans, faded thermal paper and
  phone photos), bank and card statements with ruled tables, handwritten notes.
  Rendering differs across Pillow/FreeType versions, so the rendered files are committed and the
  board pins their sha256; this script is how they were made.

    python3 build_dataset.py   # needs Pillow and pyarrow; downloads OmniDocBench.json, CORD's
                               # test split (234 MB) and three OFL fonts
"""

from __future__ import annotations

import hashlib
import io
import json
import random
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from harness import cord_reference, cord_rows, reference

HERE = Path(__file__).resolve().parent
PAGES = HERE / "pages"
CACHE = HERE / ".cache"

OMNIDOCBENCH_REVISION = "aa1ee96d106dbe53d0ae59474d75c6e6d9b53fec"
OMNIDOCBENCH = f"https://huggingface.co/datasets/opendatalab/OmniDocBench/resolve/{OMNIDOCBENCH_REVISION}"
#: Pages per OmniDocBench ``data_source``. English sources with enough clean pages; English notes
#: (1 page) and research reports (1) are too few, so EvalRank's own pages cover those kinds.
STRATA = {
    "academic_literature": 6,
    "book": 6,
    "colorful_textbook": 6,
    "exam_paper": 6,
    "magazine": 6,
    "PPT2PDF": 6,
    "newspaper": 4,
}
#: A page is eligible when its reference is this long (a near-empty slide says little; a page past
#: the upper bound may not fit the board's 4096-token reply).
MIN_CHARS, MAX_CHARS = 300, 6000

CORD_REVISION = "7f0115a4b758a71d6473b8d085751692da2fef98"
CORD = {
    "revision": CORD_REVISION,
    "url": f"https://huggingface.co/datasets/naver-clova-ix/cord-v2/resolve/{CORD_REVISION}",
    "license": "CC-BY-4.0",
    "parquet": "data/test-00000-of-00001-9c204eb3f4e11791.parquet",
    "parquet_sha256": "51c65f1788faff392abe2a0b55b023eb23e9be551c509138eaa3a832514224e7",
}
#: Test-split rows, picked by eye: legible to a person, and no printed text left unannotated (a
#: border print or an unblurred header would count against a model that reads it).
CORD_PICKS = {
    2: "folded, a hand's shadow across the items, dark room",
    5: "held up in a hand, small in a 4096 px frame",
    11: "dim, glare, under a plastic sheet",
    12: "crumpled, faded blue print, a thumb over the edge",
    20: "held by two fingers, dim, faded",
    23: "green light",
    32: "a hard shadow over half the receipt",
    36: "creased, held in a hand",
    45: "crumpled, on a patterned cloth",
    56: "far away on a wooden desk, warm cast",
    68: "curled in a palm, dot-matrix print",
    85: "long and curled in a hand, 17 items",
}
#: Rows whose annotated total differs from the printed one (row 45 prints 88.000, annotated 88,000).
CORD_TOTAL_MISREAD = {45}
FONTS_COMMIT = "4662aa00aa3cbe69de11428b65ead922c2ab9683"  # google/fonts
FONTS = {
    "mono": ("ofl/courierprime/CourierPrime-Regular.ttf", "72f793376f8e2841656bf21d77a5de010f2929bd6956a22ee848ad0c7eb978af"),
    "mono_bold": ("ofl/courierprime/CourierPrime-Bold.ttf", "ff1f38786c849d1c41fa8e447960abdb2bd75fdfb0cfcdeb524fad65a5af3638"),
    "sans": ("ofl/inter/Inter%5Bopsz,wght%5D.ttf", "29160a80ff49ddcab2c97711247e08b1fab27a484a329ce8b813d820dc559031"),
    "hand": ("ofl/caveat/Caveat%5Bwght%5D.ttf", "0bdb6b660482d31531b3945849fba5916b3ef8695da7024a9e6b9ee3c4157988"),
}


def _fetch(url: str, sha256: str | None = None) -> bytes:
    CACHE.mkdir(exist_ok=True)
    path = CACHE / hashlib.sha256(url.encode()).hexdigest()[:16]
    data = path.read_bytes() if path.exists() else urllib.request.urlopen(url, timeout=120).read()  # noqa: S310 - pinned https
    if sha256 and hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f"{url} does not match its pinned sha256")
    path.write_bytes(data)
    return data


def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    path, sha = FONTS[kind]
    return ImageFont.truetype(io.BytesIO(_fetch(f"https://raw.githubusercontent.com/google/fonts/{FONTS_COMMIT}/{path}", sha)), size)


# --- OmniDocBench --------------------------------------------------------------------------------


def omnidocbench_items(raw: bytes) -> list[dict]:
    pages = json.loads(raw)
    picked = []
    for source, count in STRATA.items():
        pool = []
        for page in pages:
            attr = page["page_info"]["page_attribute"]
            cats = {d["category_type"] for d in page["layout_dets"]}
            if attr.get("data_source") != source or attr.get("language") != "english":
                continue
            if "figure" in cats or any(c.endswith("_mask") or c == "need_mask" for c in cats):
                continue  # masked regions have no reference; a figure's own text (axes, labels) has none either
            text = reference(page)
            if MIN_CHARS <= len(text) <= MAX_CHARS:
                pool.append((hashlib.sha256(page["page_info"]["image_path"].encode()).hexdigest(), page, text))
        for _, page, text in sorted(pool, key=lambda p: p[0])[:count]:
            name = page["page_info"]["image_path"]
            image = _fetch(f"{OMNIDOCBENCH}/images/{urllib.parse.quote(name)}")
            picked.append({
                "id": f"omnidocbench-{hashlib.sha256(name.encode()).hexdigest()[:12]}",
                "type": source,
                "source": "omnidocbench",
                "image": f"images/{name}",
                "image_sha256": hashlib.sha256(image).hexdigest(),
                "fields": [],
            })  # the reference is rebuilt from the pinned annotations at run time, never committed
    return picked


# --- EvalRank pages ------------------------------------------------------------------------------

RECEIPTS = [
    {
        "id": "receipt-grocery-scan",
        "capture": "scan",
        "lines": [
            "**GREENLEAF MARKET**", "418 Alder Street", "Portland, OR 97204", "Tel (503) 555-0142", "",
            "03/14/2026  10:42 AM", "Store 0217  Reg 04  Trans 58812", "",
            "Organic Bananas      1.29 lb  @0.79   1.02", "Whole Milk 1 gal                 4.49", "Sourdough Loaf                   5.99",
            "Eggs Large 12ct                  3.89", "Cheddar Block 8oz                4.25", "Baby Spinach 5oz                 3.49",
            "Coffee Beans 12oz              12.99", "Greek Yogurt 32oz                5.79", "",
            "SUBTOTAL                        41.91", "TAX 0.0%                         0.00", "**TOTAL                          41.91**", "",
            "VISA ************4417           41.91", "AUTH 083341", "", "ITEMS SOLD 8", "THANK YOU FOR SHOPPING LOCAL",
        ],
        "fields": ["03/14/2026", "41.91", "4417", "083341", "12.99"],
    },
    {
        "id": "receipt-cafe-photo",
        "capture": "photo",
        "lines": [
            "**THE COPPER KETTLE**", "Cafe & Bakery", "72 Harbour Road, Bristol BS1 5TT", "VAT No. GB 284 9317 06", "",
            "Table 6   Covers 2   Server: Priya", "21/09/2026 13:17", "",
            "2 x Flat White            @3.40   6.80", "1 x Avocado Toast                9.50", "1 x Smoked Salmon Bagel          11.25",
            "1 x Lemon Drizzle Slice           3.75", "", "Subtotal                         31.30", "Service 12.5%                     3.91",
            "**Total                           35.21**", "", "Card (Mastercard **8821)          35.21", "VAT included 20%                  5.87", "",
            "Check 00451  Thank you, see you soon!",
        ],
        "fields": ["21/09/2026", "35.21", "8821", "3.91", "5.87"],
    },
    {
        "id": "receipt-hardware-faded",
        "capture": "faded",
        "lines": [
            "**NORTHSIDE HARDWARE CO.**", "1200 W Fullerton Ave", "Chicago IL 60614", "", "SALE  #  4471-0938", "11/02/2026  4:58 PM", "",
            "2  WOOD SCREW #8x1-1/4 100PK  @6.97  13.94", "1  DRILL BIT SET 21PC             24.99", "3  PAINTERS TAPE 1.88IN @7.48    22.44",
            "1  LED BULB A19 4PK               11.98", "1  EXTENSION CORD 25FT            16.47", "",
            "SUBTOTAL                          89.82", "SALES TAX 10.25%                   9.21", "**TOTAL                             99.03**", "",
            "CASH                             100.00", "CHANGE                             0.97", "", "RETURNS WITHIN 90 DAYS WITH RECEIPT",
        ],
        "fields": ["11/02/2026", "99.03", "9.21", "4471-0938", "0.97"],
    },
    {
        "id": "receipt-fuel-photo",
        "capture": "photo",
        "lines": [
            "**RIVERBEND FUEL STOP**", "Exit 41, Hwy 9", "Millbrook NY 12545", "", "Date: 2026-07-30   Time: 07:12",
            "Pump: 06   Invoice: 552918", "", "Product: Unleaded 87", "Gallons:        12.384", "Price/Gal:      $3.459", "Fuel Sale:      $42.84",
            "", "Coffee 20oz                 $2.29", "", "**TOTAL               $45.13**", "", "DEBIT  XXXXXXXXXXXX0356", "Approval: 61C7Q2", "", "Have a safe trip!",
        ],
        "fields": ["2026-07-30", "45.13", "12.384", "0356", "61C7Q2"],
    },
]

#: Pages with nothing to read in places: an invented number there is a hallucination.
SMUDGED_RECEIPT = {
    "id": "receipt-smudged-photo",
    "capture": "photo",
    "lines": [
        "**BAYVIEW PHARMACY**", "2210 Shoreline Blvd", "Mountain View CA 94043", "", "Rx 0083321   10/19/2026  6:41 PM", "",
        "Allergy Relief 24ct              14.99", "Saline Nasal Spray                 6.49", "Vitamin D3 2000IU 90ct            11.29",
        "Hand Sanitizer 8oz                 3.99", "", "SUBTOTAL                          36.76", "TAX                                1.84",
        "**TOTAL                             38.60**", "", "VISA ************5508", "Thank you for choosing Bayview",
    ],
    # Lines whose amount is under a water stain: the reference keeps only what is legible.
    "smudge": {12: "TAX", 13: "**TOTAL**"},
    "fields": ["10/19/2026", "36.76", "5508", "14.99"],
}

FORM = {
    "id": "form-blank-fields-scan",
    "capture": "scan",
    "title": "Expense Reimbursement Request",
    "lines": [
        "Employee name: Rosa Delgado", "Department: Field Operations", "Employee ID: ____________", "Cost center: 4410",
        "Trip purpose: Site survey, Fresno", "Date of travel: ____ / ____ / ________", "Mileage (miles): ________",
        "Lodging total: $ ________", "Meals total: $ 64.20", "Amount requested: $ ________", "",
        "Approver signature: ____________________", "Date approved: ____________",
    ],
    "fields": ["Rosa Delgado", "4410", "64.20"],
}

STATEMENTS = [
    {
        "id": "statement-checking-scan",
        "capture": "scan",
        "title": ["**Cedar Valley Credit Union**", "Checking Account Statement", "Account: 4108-22-7719   Period: 01 Oct 2026 - 31 Oct 2026", "Member: Dana R. Whitfield"],
        "header": ["Date", "Description", "Withdrawals", "Deposits", "Balance"],
        "rows": [
            ["10/01", "Opening balance", "", "", "2,418.36"],
            ["10/02", "Payroll - Brightwave Inc", "", "3,250.00", "5,668.36"],
            ["10/03", "Rent - Maple Court Apts", "1,675.00", "", "3,993.36"],
            ["10/07", "Card 4417 Greenleaf Market", "41.91", "", "3,951.45"],
            ["10/09", "Transfer to Savings 3302", "500.00", "", "3,451.45"],
            ["10/12", "Portland General Electric", "88.17", "", "3,363.28"],
            ["10/16", "Payroll - Brightwave Inc", "", "3,250.00", "6,613.28"],
            ["10/19", "Check 1043", "220.00", "", "6,393.28"],
            ["10/23", "Comcast Xfinity", "79.99", "", "6,313.29"],
            ["10/28", "Dividend", "", "4.12", "6,317.41"],
            ["10/31", "Closing balance", "", "", "6,317.41"],
        ],
        "footer": ["Total withdrawals 2,605.07   Total deposits 6,504.12"],
        "fields": ["4108-22-7719", "6,317.41", "1,675.00", "2,605.07", "6,504.12", "88.17"],
    },
    {
        "id": "statement-card-photo",
        "capture": "photo",
        "title": ["**Harborline Bank Visa Signature**", "Statement closing date: November 18, 2026", "Card ending 2093   Payment due: December 13, 2026"],
        "header": ["Trans date", "Merchant", "Category", "Amount"],
        "rows": [
            ["10/20", "Delta Air Lines 0062", "Travel", "412.60"],
            ["10/22", "Whole Foods Market #10234", "Groceries", "96.38"],
            ["10/25", "Uber Trip", "Transport", "23.15"],
            ["10/29", "Netflix.com", "Streaming", "15.49"],
            ["11/02", "Payment - Thank you", "Payment", "-850.00"],
            ["11/06", "Shell Oil 57442", "Fuel", "48.02"],
            ["11/11", "Amazon Mktp US", "Shopping", "67.91"],
            ["11/15", "Annual fee", "Fees", "95.00"],
        ],
        "footer": ["New balance: $1,284.77   Minimum payment due: $35.00"],
        "fields": ["2093", "1,284.77", "35.00", "412.60", "-850.00", "December 13, 2026"],
    },
    {
        "id": "statement-savings-scan",
        "capture": "scan",
        "title": ["**Northgate Savings Bank**", "Quarterly Savings Statement   Q3 2026", "Account 3302-55-0418   Interest rate 3.85% APY"],
        "header": ["Month", "Opening", "Deposits", "Interest", "Closing"],
        "rows": [
            ["July", "12,040.00", "500.00", "38.71", "12,578.71"],
            ["August", "12,578.71", "500.00", "40.44", "13,119.15"],
            ["September", "13,119.15", "750.00", "42.18", "13,911.33"],
        ],
        "footer": ["Interest paid this quarter: 121.33", "Year-to-date interest: 342.90"],
        "fields": ["3302-55-0418", "13,911.33", "121.33", "342.90", "3.85%"],
    },
]

NOTES = [
    {
        "id": "note-meeting-scan",
        "capture": "scan",
        "lines": ["Mon 9 Nov - vendor call w/ Kestrel Labs", "- quote came in at $18,400 / yr", "- wants 2 yr term, we said 1 yr", "- SLA 99.9%, credits after 43 min",
                  "- send contract to legal by Fri 13th", "", "Follow up: ask Omar about SSO pricing", "Call back: (617) 555-0193"],
        "fields": ["18,400", "99.9%", "(617) 555-0193", "Kestrel"],
    },
    {
        "id": "note-todo-photo",
        "capture": "photo",
        "lines": ["To do this week", "", "1. Renew car registration (due 11/30)", "2. Pay plumber $260 - invoice #7714", "3. Book dentist for Maya",
                  "4. Return library books", "5. Transfer $1,200 to savings", "6. Order printer ink (HP 67XL)"],
        "fields": ["11/30", "$260", "7714", "$1,200", "67XL"],
    },
    {
        "id": "note-phone-message-scan",
        "capture": "scan",
        "lines": ["WHILE YOU WERE OUT", "", "For: Mr. Alvarez", "From: Janet Cole, Brightstone Insurance", "Phone: 212-555-0168 ext 42",
                  "Date: Dec 2   Time: 3:15 pm", "", "Re: claim no. BX-2210-584", "Adjuster visit moved to Thurs 10am.", "Please call to confirm."],
        "fields": ["212-555-0168", "BX-2210-584", "42", "3:15"],
    },
]

def _strip_bold(line: str) -> tuple[str, bool]:
    return (line[2:-2], True) if line.startswith("**") and line.endswith("**") else (line, False)


def _receipt(spec: dict, rng: random.Random) -> Image.Image:
    width, size, pad = 620, 22, 34
    regular, bold = font("mono", size), font("mono_bold", size)
    height = pad * 2 + len(spec["lines"]) * int(size * 1.35)
    img = Image.new("L", (width, height), 250)
    draw = ImageDraw.Draw(img)
    ink = 120 if spec["capture"] == "faded" else 20
    for i, raw in enumerate(spec["lines"]):
        text, is_bold = _strip_bold(raw)
        f = bold if is_bold else regular
        x = (width - draw.textlength(text, font=f)) / 2 if i < 4 or "THANK" in text.upper() or "Thank" in text else pad
        draw.text((x, pad + i * int(size * 1.35)), text, font=f, fill=ink + rng.randint(-8, 8))
    for i in spec.get("smudge", {}):  # a water stain over the amount: unreadable, not just faint
        top = pad + i * int(size * 1.35) - 6
        box = (int(width * 0.58), top, width - pad + 10, top + int(size * 1.35) + 12)
        stain = img.crop(box).filter(ImageFilter.GaussianBlur(9))
        img.paste(stain.point(lambda v: 150 + v * 0.35), box)
    if spec["capture"] == "faded":  # thermal paper fades unevenly from one edge
        fade = Image.linear_gradient("L").resize((width, height)).point(lambda v: v * 0.35)
        img = Image.composite(Image.new("L", img.size, 250), img, fade)
    return img


def _form(spec: dict) -> Image.Image:
    img = Image.new("L", (1275, 1650), 255)
    draw = ImageDraw.Draw(img)
    title = font("sans", 34)
    title.set_variation_by_name("Bold")
    draw.text((110, 110), spec["title"], font=title, fill=10)
    body = font("sans", 25)
    for i, line in enumerate(spec["lines"]):
        draw.text((110, 210 + i * 66), line, font=body, fill=15)
    return img


def _statement(spec: dict, rng: random.Random) -> Image.Image:
    w, h = 1275, 1650  # US letter at 150 dpi, as a PDF page is rendered for reading
    img = Image.new("L", (w, h), 255)
    draw = ImageDraw.Draw(img)
    y = 90
    for i, raw in enumerate(spec["title"]):
        text, is_bold = _strip_bold(raw)
        f = font("sans", 34 if i == 0 else 22)
        if is_bold:
            f.set_variation_by_name("Bold")
        draw.text((90, y), text, font=f, fill=10)
        y += 52 if i == 0 else 34
    y += 30
    cols = len(spec["header"])
    widths = [w - 180] * cols
    widths = {4: [130, 455, 180, 180, 150], 5: [120, 400, 175, 160, 240]}.get(cols, widths)
    if cols == 5 and spec["header"][0] == "Month":
        widths = [190, 230, 190, 190, 295]
    xs = [90]
    for wd in widths:
        xs.append(xs[-1] + wd)
    head_font, body_font = font("sans", 21), font("sans", 21)
    head_font.set_variation_by_name("SemiBold")
    row_h = 46
    for r, row in enumerate([spec["header"], *spec["rows"]]):
        if r == 0:
            draw.rectangle([xs[0], y, xs[-1], y + row_h], fill=225)
        for c, cell in enumerate(row):
            f = head_font if r == 0 else body_font
            numeric = c > 1 or (cols == 5 and spec["header"][0] == "Month" and c > 0)
            tx = xs[c + 1] - 14 - draw.textlength(cell, font=f) if numeric and r else xs[c] + 12
            draw.text((tx, y + 11), cell, font=f, fill=15)
        draw.line([xs[0], y + row_h, xs[-1], y + row_h], fill=120, width=1)  # ruled rows
        y += row_h
    for x in xs:
        draw.line([x, y - row_h * (len(spec["rows"]) + 1), x, y], fill=150, width=1)
    y += 40
    for line in spec["footer"]:
        f = font("sans", 22)
        draw.text((90, y), line, font=f, fill=10)
        y += 36
    draw.text((90, h - 80), "Page 1 of 1", font=font("sans", 17), fill=90)
    return img


def _handwriting(spec: dict, rng: random.Random) -> Image.Image:
    w, h = 1275, 1650
    img = Image.new("RGB", (w, h), (252, 251, 244))
    draw = ImageDraw.Draw(img)
    gap = 62
    for y in range(160, h - 60, gap):  # ruled paper
        draw.line([0, y, w, y], fill=(170, 195, 225), width=2)
    draw.line([150, 0, 150, h], fill=(230, 150, 150), width=2)
    ink = (28, 38, 96)
    y = 160 - 8
    for line in spec["lines"]:
        y += gap
        if not line:
            continue
        x = 175 + rng.randint(-6, 6)
        for word in line.split(" "):
            f = font("hand", int(44 * rng.uniform(0.94, 1.06)))
            f.set_variation_by_axes([rng.choice([400, 500, 600])])
            box = f.getbbox(word)
            tile = Image.new("RGBA", (box[2] + 12, box[3] + 16), (0, 0, 0, 0))
            ImageDraw.Draw(tile).text((6, 4), word, font=f, fill=(*ink, rng.randint(215, 255)))
            tile = tile.rotate(rng.uniform(-2.5, 2.5), resample=Image.BICUBIC, expand=True)
            img.paste(tile, (x, y - tile.height + rng.randint(-3, 3)), tile)
            x += tile.width + int(f.size * 0.22)
    return img


def _as_page(doc: Image.Image, size: tuple[int, int] = (1275, 1650)) -> Image.Image:
    if doc.size == size:
        return doc.convert("RGB")
    page = Image.new("RGB", size, (255, 255, 255))
    page.paste(doc.convert("RGB"), ((size[0] - doc.width) // 2, 80))
    return page


def _noise(size: tuple[int, int], rng: random.Random) -> Image.Image:
    """Gray grain from the page's own seed (Pillow's effect_noise is unseeded)."""
    return Image.frombytes("L", size, rng.randbytes(size[0] * size[1])).convert("RGB")


def _scan(doc: Image.Image, rng: random.Random) -> tuple[bytes, str]:
    page = _as_page(doc).rotate(rng.uniform(-0.8, 0.8), resample=Image.BICUBIC, fillcolor=(255, 255, 255))
    page = Image.blend(page, _noise(page.size, rng), 0.04).convert("L")
    out = io.BytesIO()
    page.save(out, "PNG", optimize=True)
    return out.getvalue(), "png"


def _photo(doc: Image.Image, rng: random.Random) -> tuple[bytes, str]:
    """A phone photo of the page: on a desk, tilted in perspective, a soft shadow, blur, JPEG."""
    doc = doc.convert("RGB")
    bw, bh = int(doc.width * 1.35), int(doc.height * 1.25)
    desk = Image.new("RGB", (bw, bh), (122, 98, 74))
    desk = Image.blend(desk, _noise((bw, bh), rng), 0.18)
    ox, oy = (bw - doc.width) // 2, (bh - doc.height) // 2
    desk.paste(doc, (ox, oy))
    # Perspective: map the output corners onto a slightly skewed quad of the input.
    j = lambda s: rng.uniform(-s, s)  # noqa: E731
    dx, dy = bw * 0.06, bh * 0.05
    src = [(0 + dx + j(dx / 2), 0 + dy + j(dy / 3)), (bw - dx * 0.4 + j(dx / 3), 0 + j(dy / 3)),
           (bw + j(dx / 4), bh - dy * 0.3 + j(dy / 3)), (0 + j(dx / 4), bh - dy * 0.8 + j(dy / 3))]
    dst = [(0, 0), (bw, 0), (bw, bh), (0, bh)]
    photo = desk.transform((bw, bh), Image.PERSPECTIVE, _coeffs(dst, src), Image.BICUBIC)
    shade = Image.linear_gradient("L").rotate(rng.uniform(20, 70), expand=False).resize((bw, bh)).point(lambda v: 150 + v * 0.42)
    photo = Image.composite(photo, Image.new("RGB", photo.size, (0, 0, 0)), shade)
    photo = photo.filter(ImageFilter.GaussianBlur(rng.uniform(0.8, 1.3)))
    photo.thumbnail((2048, 2048))
    first = io.BytesIO()
    photo.save(first, "JPEG", quality=70)
    out = io.BytesIO()
    Image.open(first).save(out, "JPEG", quality=85)  # a messaging app recompresses it
    return out.getvalue(), "jpg"


def _coeffs(dst: list, src: list) -> list[float]:
    """Perspective coefficients mapping output points ``dst`` to input points ``src`` (8x8 solve)."""
    rows, rhs = [], []
    for (x, y), (u, v) in zip(dst, src, strict=True):
        rows.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        rows.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        rhs.extend([u, v])
    n = 8
    a = [r + [b] for r, b in zip(rows, rhs, strict=True)]
    for i in range(n):  # Gauss-Jordan with partial pivoting
        p = max(range(i, n), key=lambda r: abs(a[r][i]))
        a[i], a[p] = a[p], a[i]
        for r in range(n):
            if r != i:
                f = a[r][i] / a[i][i]
                a[r] = [x - f * y for x, y in zip(a[r], a[i], strict=True)]
    return [a[i][n] / a[i][i] for i in range(n)]


def _markdown_table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def own_items() -> list[dict]:
    PAGES.mkdir(exist_ok=True)
    built = []
    specs = [("receipt", s) for s in [*RECEIPTS, SMUDGED_RECEIPT]] + [("bank_statement", s) for s in STATEMENTS]
    specs += [("handwritten_note", s) for s in NOTES] + [("form", FORM)]
    for kind, spec in specs:
        rng = random.Random(spec["id"])  # one seed per page, from its id
        if kind == "receipt":
            legible = [spec.get("smudge", {}).get(i, line) for i, line in enumerate(spec["lines"])]
            doc, ref = _receipt(spec, rng), "\n".join(legible)
        elif kind == "bank_statement":
            doc = _statement(spec, rng)
            ref = "\n\n".join(["\n".join(spec["title"]), _markdown_table(spec["header"], spec["rows"]), "\n".join(spec["footer"]), "Page 1 of 1"])
        elif kind == "form":
            doc, ref = _form(spec), "\n".join([spec["title"], *spec["lines"]])
        else:
            doc, ref = _handwriting(spec, rng), "\n".join(spec["lines"])
        data, ext = (_photo if spec["capture"] == "photo" else _scan)(doc, rng)
        name = f"{spec['id']}.{ext}"
        (PAGES / name).write_bytes(data)
        built.append({
            "id": spec["id"],
            "type": kind,
            "source": "evalrank",
            "image": f"pages/{name}",
            "image_sha256": hashlib.sha256(data).hexdigest(),
            "reference": ref,
            "fields": spec.get("fields", []),
        })
    return built


def cord_items() -> list[dict]:
    rows = cord_rows({"cord": CORD})
    items = []
    for row, why in CORD_PICKS.items():
        truth = json.loads(rows[row]["ground_truth"])
        total = (truth["gt_parse"].get("total") or {}).get("total_price")
        assert cord_reference(truth), row
        items.append({
            "id": f"cord-test-{row:03d}",
            "type": "receipt_photo",
            "source": "cord",
            "row": row,
            "note": why,
            "image_sha256": hashlib.sha256(rows[row]["image"]["bytes"]).hexdigest(),
            "fields": [total] if isinstance(total, str) and row not in CORD_TOTAL_MISREAD else [],
        })
    return items


def main() -> None:
    raw = _fetch(f"{OMNIDOCBENCH}/OmniDocBench.json")
    items = omnidocbench_items(raw) + own_items() + cord_items()
    doc = {
        "license": "Apache-2.0",
        "attribution": "OmniDocBench pages and references (opendatalab, Apache-2.0); CORD v2 receipt photos and annotations (NAVER Clova, CC-BY-4.0); EvalRank document-reading pages (solozerolabs/evalrank)",
        "omnidocbench": {"revision": OMNIDOCBENCH_REVISION, "url": OMNIDOCBENCH, "license": "Apache-2.0",
                         "json_sha256": hashlib.sha256(raw).hexdigest()},
        "cord": CORD,
        "items": items,
    }
    (HERE / "items.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(items)} pages")


if __name__ == "__main__":
    main()
