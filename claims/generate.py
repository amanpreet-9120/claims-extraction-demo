"""
Generate the sample claim file: the documents a claims firm receives, plus the answer key.

Everything here is fictional sample data (no real insured, carrier or contractor). Because we generate the
documents ourselves, we know every correct value and every planted mistake, which is what lets the demo
measure its own accuracy.

    python -m claims generate            # writes sample_claim/ (documents) and sample_claim/answer_key.json

Documents produced:
    estimate.pdf         contractor estimate, Xactimate-style line items by room (text PDF, several pages)
    policy.pdf           policy declarations (text PDF)
    adjuster_report.pdf  field adjuster's narrative report (text PDF)
    proof_of_loss.pdf    signed proof of loss, scanned: an image-only PDF with no text layer
    photos/*.jpg         damage photos with EXIF date and caption
    payments.csv         payment ledger from the carrier
"""
from __future__ import annotations

import csv
import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "sample_claim"

CLAIM = {
    "claim_no": "CLM-2026-04417",
    "insured": "Dana Whitfield",
    "property": "1842 Larkspur Lane, Cedar Bluff, TX 75104",
    "carrier": "Harborline Mutual Insurance (fictional)",
    "policy_no": "HM-HO3-448812",
    "policy_start": "2026-03-01",
    "policy_end": "2027-03-01",
    "date_of_loss": "2026-08-14",
    "cause": "Wind and wind-driven rain",
    "contractor": "Bluestem Restoration LLC (fictional)",
    "estimate_date": "2026-08-29",
    "coverage": {"A": 420000.00, "B": 42000.00, "C": 210000.00, "D": 84000.00},
    "deductible": 2500.00,
    "tax_rate": 0.04,
    "overhead": 0.10,
    "profit": 0.10,
}

# room, coverage (A dwelling / B other structures), code, description, unit, unit price, quantity, depreciation %
ITEMS = [
    ("Roof", "A", "RFG 300S", "Remove 3 tab - 25 yr. - comp. shingle roofing", "SQ", 62.40, 24.33, 0.0),
    ("Roof", "A", "RFG 300", "3 tab - 25 yr. - comp. shingle roofing - w/out felt", "SQ", 248.90, 27.00, 0.40),
    ("Roof", "A", "RFG FELT15", "Roofing felt - 15 lb.", "SQ", 31.75, 24.33, 0.40),
    ("Roof", "A", "RFG DRIP", "Drip edge", "LF", 2.94, 212.00, 0.40),
    ("Roof", "A", "RFG VENTR", "Ridge vent - aluminum", "LF", 8.62, 46.00, 0.40),
    ("Roof", "A", "RFG FLPIPE", "Flashing - pipe jack", "EA", 41.20, 3.00, 0.40),
    ("Roof", "A", "RFG GUTR", "R&R Gutter / downspout - aluminum - 5 in.", "LF", 9.86, 128.00, 0.30),
    ("Kitchen", "A", "WTR DRYOUT", "Tear out wet drywall, cleanup, bag for disposal", "SF", 1.86, 412.00, 0.0),
    ("Kitchen", "A", "DRY 1/2", "1/2 in. drywall - hung, taped, ready for paint", "SF", 2.18, 412.00, 0.0),
    ("Kitchen", "A", "PNT SP", "Seal/prime then paint the walls (2 coats)", "SF", 1.07, 486.00, 0.25),
    ("Kitchen", "A", "CAB LOW", "Cabinetry - lower (base) units", "LF", 214.60, 14.00, 0.20),
    ("Kitchen", "A", "FCV LAM", "Laminate - simulated wood flooring", "SF", 4.92, 182.00, 0.20),
    ("Kitchen", "A", "PLM DISH", "Dishwasher - Detach & reset", "EA", 156.30, 1.00, 0.0),
    ("Living Room", "A", "DRY 1/2", "1/2 in. drywall - hung, taped, ready for paint", "SF", 2.18, 296.00, 0.0),
    ("Living Room", "A", "PNT SP", "Seal/prime then paint the walls (2 coats)", "SF", 1.07, 538.00, 0.25),
    ("Living Room", "A", "FCC CARPET", "Carpet", "SF", 3.66, 264.00, 0.35),
    ("Living Room", "A", "FCC PAD", "Carpet pad", "SF", 0.71, 264.00, 0.35),
    ("Living Room", "A", "TRM BASE", "Baseboard - 3 1/4 in.", "LF", 3.48, 66.00, 0.15),
    ("Living Room", "A", "PNT BASE", "Paint baseboard - two coats", "LF", 1.28, 66.00, 0.25),
    ("Master Bedroom", "A", "DRY CEIL", "1/2 in. drywall - ceiling", "SF", 2.41, 168.00, 0.0),
    ("Master Bedroom", "A", "INS BATT", "Batt insulation - 10 in. - R30", "SF", 1.52, 168.00, 0.0),
    ("Master Bedroom", "A", "PNT CEIL", "Paint the ceiling - two coats", "SF", 1.11, 168.00, 0.25),
    ("Master Bedroom", "A", "FCC CARPET", "Carpet", "SF", 3.66, 196.00, 0.35),
    ("Hallway", "A", "PNT SP", "Seal/prime then paint the walls (2 coats)", "SF", 1.07, 212.00, 0.25),
    ("Hallway", "A", "TRM BASE", "Baseboard - 3 1/4 in.", "LF", 3.48, 38.00, 0.15),
    ("Hallway", "A", "ELE SWITCH", "Switch - Detach & reset", "EA", 18.40, 2.00, 0.0),
    ("Fence", "B", "FNC WD6", "Wood fence 5 ft - 6 ft high - treated", "LF", 38.75, 84.00, 0.30),
    ("Fence", "B", "FNC GATE", "Wood gate 5 ft - 6 ft high", "EA", 412.00, 1.00, 0.30),
    ("Fence", "B", "PNT FNC", "Stain/finish wood fence", "SF", 0.94, 504.00, 0.25),
]

# (file, room, caption, exif date) - the Master Bedroom has no photo (planted), one photo predates the loss (planted)
PHOTOS = [
    ("photo_01_roof.jpg", "Roof", "Roof - missing and creased shingles, north slope", "2026:08:16 10:12:40"),
    ("photo_02_roof.jpg", "Roof", "Roof - torn ridge vent and lifted drip edge", "2026:08:16 10:19:05"),
    ("photo_03_kitchen.jpg", "Kitchen", "Kitchen - water-stained drywall above base cabinets", "2026:08:16 11:02:51"),
    ("photo_04_living.jpg", "Living Room", "Living room - wet carpet and swollen baseboard", "2026:07:30 15:44:10"),
    ("photo_05_hallway.jpg", "Hallway", "Hallway - water marks on lower wall", "2026:08:16 11:21:33"),
    ("photo_06_fence.jpg", "Fence", "Fence - two sections and the gate blown down", "2026:08:16 09:48:02"),
]

PLANTED = [
    {"id": "P1", "kind": "line_math", "where": "estimate, Kitchen, line 9",
     "description": "Line total is $91.00 higher than quantity x unit price + tax."},
    {"id": "P2", "kind": "room_subtotal", "where": "estimate, Hallway subtotal",
     "description": "Hallway subtotal is $150.00 higher than the sum of its lines."},
    {"id": "P3", "kind": "duplicate_line", "where": "estimate, Living Room",
     "description": "The carpet line is listed twice."},
    {"id": "P4", "kind": "deductible_twice", "where": "payments.csv",
     "description": "The deductible is taken off the ACV payment and then charged again as its own line."},
    {"id": "P5", "kind": "date_mismatch", "where": "proof_of_loss.pdf",
     "description": "The proof of loss gives 08/15/2026 as the date of loss; every other document says 08/14/2026."},
    {"id": "P6", "kind": "missing_photo", "where": "photos/",
     "description": "Master Bedroom has line items in the estimate but no photo."},
    {"id": "P7", "kind": "photo_before_loss", "where": "photos/photo_04_living.jpg",
     "description": "The living room photo is dated 30 Jul 2026, two weeks before the loss."},
]


def money(v: float) -> str:
    return f"{v:,.2f}"


def r2(v: float) -> float:
    return round(v + 1e-9, 2)


@dataclass
class Line:
    no: int
    room: str
    coverage: str
    code: str
    description: str
    unit: str
    unit_price: float
    qty: float
    tax: float
    rcv: float
    dep: float
    acv: float
    page: int = 0


def build_lines() -> List[Line]:
    lines: List[Line] = []
    for room, cov, code, desc, unit, price, qty, dep_pct in ITEMS:
        ext = r2(qty * price)
        tax = r2(ext * CLAIM["tax_rate"])
        rcv = r2(ext + tax)
        dep = r2(rcv * dep_pct)
        lines.append(Line(0, room, cov, code, desc, unit, price, qty, tax, rcv, dep, r2(rcv - dep)))
        if room == "Living Room" and code == "FCC CARPET":  # P3: the carpet line is entered twice
            lines.append(Line(0, room, cov, code, desc, unit, price, qty, tax, rcv, dep, r2(rcv - dep)))
    for i, ln in enumerate(lines, 1):
        ln.no = i
        if ln.room == "Kitchen" and ln.code == "DRY 1/2":  # P1: printed total is $91.00 too high
            ln.rcv = r2(ln.rcv + 91.00)
            ln.acv = r2(ln.rcv - ln.dep)
    return lines


def room_totals(lines: List[Line]) -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    for ln in lines:
        t = out.setdefault(ln.room, {"rcv": 0.0, "dep": 0.0, "acv": 0.0})
        t["rcv"] = r2(t["rcv"] + ln.rcv)
        t["dep"] = r2(t["dep"] + ln.dep)
        t["acv"] = r2(t["acv"] + ln.acv)
    printed = {k: dict(v) for k, v in out.items()}
    printed["Hallway"]["rcv"] = r2(printed["Hallway"]["rcv"] + 150.00)  # P2
    printed["Hallway"]["acv"] = r2(printed["Hallway"]["acv"] + 150.00)
    return printed


def summary(lines: List[Line], rooms: Dict[str, Dict[str, float]]) -> Dict[str, float]:
    """The estimate's own summary page: built from the printed room subtotals, so P2 flows into the totals."""
    tax = r2(sum(ln.tax for ln in lines))
    rcv_lines = r2(sum(r["rcv"] for r in rooms.values()))
    items = r2(rcv_lines - tax)
    overhead = r2((items + tax) * CLAIM["overhead"])
    profit = r2((items + tax) * CLAIM["profit"])
    rcv = r2(items + tax + overhead + profit)
    dep = r2(sum(r["dep"] for r in rooms.values()))
    acv = r2(rcv - dep)
    net = r2(acv - CLAIM["deductible"])
    return {"line_item_total": items, "sales_tax": tax, "overhead": overhead, "profit": profit,
            "rcv": rcv, "depreciation": dep, "acv": acv, "deductible": CLAIM["deductible"], "net_claim": net}


# ---------------------------------------------------------------- PDFs

def _header(c: canvas.Canvas, title: str, sub: str, page: int, total: int) -> float:
    w, h = letter
    c.setFillColorRGB(0.12, 0.27, 0.36)
    c.rect(0, h - 64, w, 64, stroke=0, fill=1)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(40, h - 32, title)
    c.setFont("Helvetica", 9)
    c.drawString(40, h - 48, sub)
    c.drawRightString(w - 40, h - 48, f"Page {page} of {total}")
    c.setFillColorRGB(0.6, 0.6, 0.6)
    c.setFont("Helvetica-Oblique", 7)
    c.drawString(40, 24, "SAMPLE DOCUMENT - fictional data generated for a demo. Not a real claim.")
    c.setFillColorRGB(0, 0, 0)
    return h - 90


def write_estimate(path: Path, lines: List[Line], rooms, summ) -> None:
    per_page = 9
    room_order = list(dict.fromkeys(ln.room for ln in lines))
    pages: List[List] = [[]]
    for room in room_order:
        chunk = [ln for ln in lines if ln.room == room]
        block = [("room", room)] + [("line", ln) for ln in chunk] + [("subtotal", room)]
        if len(pages[-1]) + len(block) > per_page + 2:
            pages.append([])
        pages[-1].extend(block)
    total = len(pages) + 1
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setTitle(f"Estimate {CLAIM['claim_no']}")
    sub = f"{CLAIM['contractor']}  |  Insured: {CLAIM['insured']}  |  Claim {CLAIM['claim_no']}  |  Estimate date {CLAIM['estimate_date']}"
    for p, items in enumerate(pages, 1):
        y = _header(c, "PROPERTY ESTIMATE - LINE ITEM DETAIL", sub, p, total)
        if p == 1:
            c.setFont("Helvetica", 9)
            for label, val in (("Property:", CLAIM["property"]), ("Date of loss:", "08/14/2026"),
                               ("Type of loss:", CLAIM["cause"]), ("Price list:", "TXDA8X_AUG26 (sample)")):
                c.drawString(40, y, f"{label} {val}")
                y -= 13
            y -= 8
        c.setFont("Courier-Bold", 7.4)
        c.drawString(40, y, f"{'#':>3}  {'CODE':<10} {'DESCRIPTION':<52} {'QTY':>8} {'UNIT':<3} {'UNIT PRICE':>10} {'TAX':>8} {'RCV':>10} {'DEPREC.':>9} {'ACV':>10}")
        y -= 6
        c.line(40, y, 572, y)
        y -= 12
        for kind, item in items:
            if kind == "room":
                c.setFont("Helvetica-Bold", 10)
                cov = "Dwelling (Coverage A)" if item != "Fence" else "Other Structures (Coverage B)"
                c.drawString(40, y, f"{item}  -  {cov}")
                y -= 14
            elif kind == "line":
                ln = item
                ln.page = p
                c.setFont("Courier", 7.4)
                c.drawString(40, y, f"{ln.no:>3}  {ln.code:<10} {ln.description[:52]:<52} {ln.qty:>8.2f} {ln.unit:<3} {money(ln.unit_price):>10} {money(ln.tax):>8} {money(ln.rcv):>10} {money(ln.dep):>9} {money(ln.acv):>10}")
                y -= 12
            else:
                t = rooms[item]
                c.setFont("Courier-Bold", 7.4)
                c.drawString(40, y, f"{'':>3}  {'':<10} {('Totals: ' + item):<52} {'':>8} {'':<3} {'':>10} {'':>8} {money(t['rcv']):>10} {money(t['dep']):>9} {money(t['acv']):>10}")
                y -= 20
        c.showPage()
    y = _header(c, "PROPERTY ESTIMATE - SUMMARY", sub, total, total)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(40, y, "Summary for Dwelling and Other Structures")
    y -= 24
    rows = [("Line Item Total", summ["line_item_total"]), ("Material Sales Tax", summ["sales_tax"]),
            ("Overhead (10%)", summ["overhead"]), ("Profit (10%)", summ["profit"]),
            ("Replacement Cost Value", summ["rcv"]), ("Less Depreciation", -summ["depreciation"]),
            ("Actual Cash Value", summ["acv"]), ("Less Deductible", -summ["deductible"]),
            ("Net Claim", summ["net_claim"])]
    for label, val in rows:
        bold = label in ("Replacement Cost Value", "Actual Cash Value", "Net Claim")
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 10)
        c.drawString(60, y, label)
        c.drawRightString(400, y, ("(" + money(-val) + ")") if val < 0 else money(val))
        y -= 18
    y -= 10
    c.setFont("Helvetica", 9)
    c.drawString(60, y, "Recoverable depreciation may be claimed when repairs are completed.")
    c.showPage()
    c.save()


def write_text_pdf(path: Path, title: str, sub: str, pages: List[List[str]]) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    c.setTitle(title)
    for p, paras in enumerate(pages, 1):
        y = _header(c, title, sub, p, len(pages))
        for para in paras:
            if para.startswith("## "):
                c.setFont("Helvetica-Bold", 11)
                y -= 6
                c.drawString(40, y, para[3:])
                y -= 18
                continue
            c.setFont("Helvetica", 10)
            words, line = para.split(" "), ""
            for wd in words:
                if c.stringWidth(line + " " + wd, "Helvetica", 10) > 520:
                    c.drawString(40, y, line.strip())
                    y -= 14
                    line = ""
                line += " " + wd
            c.drawString(40, y, line.strip())
            y -= 20
        c.showPage()
    c.save()


def write_policy(path: Path) -> None:
    cv = CLAIM["coverage"]
    write_text_pdf(path, "HOMEOWNERS POLICY DECLARATIONS",
                   f"{CLAIM['carrier']}  |  Policy {CLAIM['policy_no']}", [[
        "## Policy",
        f"Policy number: {CLAIM['policy_no']}",
        "Policy form: HO-3 Special Form",
        "Policy period: 03/01/2026 to 03/01/2027, 12:01 a.m. standard time at the residence premises.",
        f"Named insured: {CLAIM['insured']}",
        f"Residence premises: {CLAIM['property']}",
        "## Coverages and limits of liability",
        f"Coverage A - Dwelling: ${money(cv['A'])}",
        f"Coverage B - Other Structures: ${money(cv['B'])}",
        f"Coverage C - Personal Property: ${money(cv['C'])}",
        f"Coverage D - Loss of Use: ${money(cv['D'])}",
        "## Deductible",
        f"All perils deductible: ${money(CLAIM['deductible'])} per occurrence.",
    ], [
        "## Loss settlement",
        "Dwelling and other structures are settled at replacement cost. The actual cash value is paid first; "
        "recoverable depreciation is paid when the repair or replacement is completed and documented.",
        "## Forms and endorsements",
        "HO 00 03 05 11 Homeowners 3 - Special Form",
        "HO 04 90 05 11 Personal Property Replacement Cost Loss Settlement",
        "HO 04 96 04 91 No Section II - Liability Coverages for Home Day Care Business",
        "## Mortgagee",
        "First mortgagee: Prairie Lakes Credit Union (fictional), loan no. 55-019384.",
    ]])


def write_report(path: Path, summ) -> None:
    write_text_pdf(path, "FIELD ADJUSTER REPORT",
                   f"{CLAIM['carrier']}  |  Claim {CLAIM['claim_no']}  |  Policy {CLAIM['policy_no']}", [[
        "## Loss details",
        f"Date of loss: 08/14/2026. Cause of loss: {CLAIM['cause'].lower()}. Date inspected: 08/16/2026.",
        f"Insured: {CLAIM['insured']}. Property: {CLAIM['property']}.",
        "## Findings",
        "A storm on the evening of 08/14/2026 removed and creased shingles on the north slope and tore the ridge vent. "
        "Wind-driven rain entered through the roof opening and wet the kitchen, living room, master bedroom and hallway. "
        "Two fence sections and the gate were blown down.",
        "Interior damage was limited to drywall, insulation, paint, base cabinets, laminate flooring, carpet and baseboard. "
        "No structural damage was found. Moisture readings in the kitchen walls were above normal at the time of inspection.",
        "## Recommendation",
        f"The contractor estimate from {CLAIM['contractor']} is consistent with the damage observed. "
        "The adjuster recommends payment of the actual cash value less the deductible, with recoverable depreciation "
        "released on proof of completed repairs.",
    ]])


def write_proof_of_loss(path: Path, summ) -> None:
    """A filled-in, signed form that was printed and scanned: an image-only PDF with no text layer."""
    W, H = 1700, 2200
    img = Image.new("RGB", (W, H), (250, 248, 240))
    d = ImageDraw.Draw(img)

    def font(size: int, hand: bool = False):
        for f in (["/System/Library/Fonts/Noteworthy.ttc", "/System/Library/Fonts/Supplemental/Bradley Hand Bold.ttf"]
                  if hand else ["/System/Library/Fonts/Supplemental/Times New Roman.ttf", "/System/Library/Fonts/Times.ttc",
                                "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"]):
            try:
                return ImageFont.truetype(f, size)
            except OSError:
                continue
        return ImageFont.load_default()

    d.text((W // 2, 140), "SWORN STATEMENT IN PROOF OF LOSS", fill=(20, 20, 20), font=font(54), anchor="mm")
    d.text((W // 2, 205), "Sample form - fictional data generated for a demo", fill=(110, 110, 110), font=font(30), anchor="mm")
    rows = [("Policy number", CLAIM["policy_no"]), ("Claim number", CLAIM["claim_no"]),
            ("Insured", CLAIM["insured"]), ("Property", CLAIM["property"]),
            ("Date of loss", "08/15/2026"),  # P5: every other document says 08/14/2026
            ("Cause of loss", "Wind & rain"), ("Full amount claimed", f"${money(summ['rcv'])}"),
            ("Less deductible", f"${money(CLAIM['deductible'])}"),
            ("Date signed", "09/02/2026")]
    y = 330
    for label, val in rows:
        d.text((150, y), label + ":", fill=(30, 30, 30), font=font(38))
        d.line((620, y + 46, 1550, y + 46), fill=(80, 80, 80), width=2)
        d.text((640, y - 8), val, fill=(20, 40, 120), font=font(46, hand=True))
        y += 120
    d.text((150, y + 40), "Signature of insured:", fill=(30, 30, 30), font=font(38))
    d.text((640, y + 20), "Dana Whitfield", fill=(20, 40, 120), font=font(64, hand=True))
    img = img.rotate(-0.8, expand=False, fillcolor=(235, 235, 230), resample=Image.BICUBIC)
    rnd = random.Random(7)
    px = img.load()
    for _ in range(9000):  # scanner speckle
        x, yy = rnd.randrange(W), rnd.randrange(H)
        px[x, yy] = (120, 120, 120)
    img = img.filter(ImageFilter.GaussianBlur(0.6)).convert("L")
    img.save(path, "PDF", resolution=200.0)


def write_photo(path: Path, room: str, caption: str, when: str, seed: int) -> None:
    """A placeholder 'photo': clearly marked as a sample, with the EXIF date and caption a real phone would add."""
    rnd = random.Random(seed)
    W, H = 1280, 860
    base = [(150, 130, 110), (120, 140, 150), (170, 165, 150), (110, 120, 100)][seed % 4]
    img = Image.new("RGB", (W, H), base)
    d = ImageDraw.Draw(img)
    for _ in range(40):
        x, y, s = rnd.randrange(W), rnd.randrange(H), rnd.randrange(40, 220)
        tone = tuple(max(0, min(255, c + rnd.randrange(-40, 40))) for c in base)
        d.ellipse((x, y, x + s, y + s * 0.6), fill=tone)
    img = img.filter(ImageFilter.GaussianBlur(6))
    d = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 34)
        fs = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 24)
    except OSError:
        f = fs = ImageFont.load_default()
    d.rectangle((0, H - 120, W, H), fill=(0, 0, 0))
    d.text((30, H - 100), caption, fill=(255, 255, 255), font=f)
    d.text((30, H - 50), f"SAMPLE PHOTO (placeholder image)  ·  {room}  ·  taken {when[:10].replace(':', '-')}",
           fill=(200, 200, 200), font=fs)
    exif = img.getexif()
    exif[0x0132] = when                # DateTime
    exif[0x010E] = caption             # ImageDescription
    exif[0x010F] = "Sample camera"     # Make
    img.save(path, "JPEG", quality=82, exif=exif)


def write_payments(path: Path, summ) -> List[Dict]:
    acv_less_ded = r2(summ["acv"] - CLAIM["deductible"])
    rows = [
        {"date": "2026-09-10", "payee": CLAIM["insured"], "description": "ACV payment, dwelling and other structures, less deductible",
         "amount": money(acv_less_ded)},
        {"date": "2026-09-10", "payee": CLAIM["insured"], "description": "Deductible",  # P4: taken off a second time
         "amount": money(-CLAIM["deductible"])},
        {"date": "2026-09-24", "payee": "Prairie Lakes Credit Union (fictional) & " + CLAIM["insured"],
         "description": "Mortgagee co-payee check reissue (no change in amount)", "amount": "0.00"},
    ]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["date", "payee", "description", "amount"])
        w.writeheader()
        w.writerows(rows)
    return rows


def main(out: Path = OUT) -> Dict:
    out.mkdir(parents=True, exist_ok=True)
    (out / "photos").mkdir(exist_ok=True)
    lines = build_lines()
    rooms = room_totals(lines)
    summ = summary(lines, rooms)
    write_estimate(out / "estimate.pdf", lines, rooms, summ)
    write_policy(out / "policy.pdf")
    write_report(out / "adjuster_report.pdf", summ)
    write_proof_of_loss(out / "proof_of_loss.pdf", summ)
    for i, (name, room, caption, when) in enumerate(PHOTOS):
        write_photo(out / "photos" / name, room, caption, when, i)
    payments = write_payments(out / "payments.csv", summ)

    correct_rooms = {}
    for ln in lines:
        t = correct_rooms.setdefault(ln.room, 0.0)
        correct_rooms[ln.room] = r2(t + ln.rcv)
    key = {
        "_about": "Answer key for the sample claim: the values printed in each document, and the mistakes planted in them.",
        "claim": CLAIM,
        "estimate": {
            "line_items": [{"no": ln.no, "room": ln.room, "coverage": ln.coverage, "code": ln.code,
                            "description": ln.description, "qty": ln.qty, "unit": ln.unit, "unit_price": ln.unit_price,
                            "tax": ln.tax, "rcv": ln.rcv, "depreciation": ln.dep, "acv": ln.acv, "page": ln.page}
                           for ln in lines],
            "room_totals": rooms,
            "summary": summ,
        },
        "proof_of_loss": {"date_of_loss": "2026-08-15", "amount_claimed": summ["rcv"], "date_signed": "2026-09-02"},
        "photos": [{"file": n, "room": r, "caption": c, "taken": w[:10].replace(":", "-")} for n, r, c, w in PHOTOS],
        "payments": payments,
        "planted_errors": PLANTED,
    }
    (out / "answer_key.json").write_text(json.dumps(key, indent=2) + "\n")
    return key


if __name__ == "__main__":
    k = main()
    print(f"sample_claim/: {len(k['estimate']['line_items'])} line items, {len(k['photos'])} photos, "
          f"{len(k['planted_errors'])} planted errors")
