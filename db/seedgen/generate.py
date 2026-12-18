#!/usr/bin/env python3
"""Deterministic seed generator for the Trident ERP demo database.

Pure stdlib. Writes, under --out (default: the repo `db/` dir):
  trident/02_seed.sql, trident/seed_manifest.json, csv/warehouse_counts.csv

Data-quality sets are disjoint by construction (see the Task 2 brief):
  duplicate customers, N90 customers, bad-email customers; H / bad-date SO headers;
  PK6 items; orphan SO lines; inventory CSV unknown-SKU / negative-qty rows.
"""
import argparse
import csv
import datetime as dt
import io
import json
import random
from pathlib import Path

N_CUST, N_DUP, N_N90, N_BADMAIL = 400, 10, 3, 15
N_VEND = 120
N_ITEMS, N_PK6, N_INACTIVE_STOCK, N_INACTIVE_NOSTOCK = 1500, 5, 20, 30
N_SO, N_SO_H, N_SO_BADDATE, N_ORPHAN = 1200, 6, 8, 12
N_PO = 400
N_CSV_UNKNOWN, N_CSV_NEG = 4, 3

TERMS = ["N30", "N45", "N60", "COD", "2/10N3", "PREPD"]
UOMS = ["EA", "CS12", "CS24", "BX", "LB", "DZ"]
SHIPS = ["UPS", "FEDX", "WC", "LTL"]
WHSES = ["01", "02", "03"]
WHSE_NAMES = {"01": "Dallas DC", "02": "Atlanta DC", "03": "Reno DC"}
STATUSES = ["O", "R", "S", "I", "X"]
STATUS_W = [20, 15, 25, 30, 10]

CODES = {
    "TERM": [("N30", "Net 30"), ("N45", "Net 45"), ("N60", "Net 60"), ("COD", "Cash on delivery"),
             ("2/10N3", "2% 10 net 30"), ("PREPD", "Prepaid"), ("N90", "Net 90")],
    "UOM": [("EA", "Each"), ("CS12", "Case of 12"), ("CS24", "Case of 24"), ("BX", "Box"),
            ("LB", "Pound"), ("DZ", "Dozen"), ("PK6", "Six pack")],
    "STAT": [("O", "Open"), ("R", "Released"), ("S", "Shipped"), ("I", "Invoiced"),
             ("X", "Cancelled"), ("H", "On hold")],
    "SHIP": [("UPS", "UPS ground"), ("FEDX", "FedEx ground"), ("WC", "Will call"), ("LTL", "LTL freight")],
    "WHSE": [("01", "Dallas DC"), ("02", "Atlanta DC"), ("03", "Reno DC")],
}

LAST = ["Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis", "Rodriguez", "Martinez",
        "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson", "Thomas", "Taylor", "Moore", "Jackson", "Martin",
        "Lee", "Perez", "Thompson", "White", "Harris", "Sanchez", "Clark", "Ramirez", "Lewis", "Robinson",
        "O'Brien", "Walker", "Young", "Allen", "King", "Wright", "Scott", "Torres", "Nguyen", "Hill"]
FIRST = ["James", "Mary", "Robert", "Patricia", "John", "Jennifer", "Michael", "Linda", "David", "Elizabeth",
         "William", "Barbara", "Richard", "Susan", "Joseph", "Jessica", "Thomas", "Sarah", "Daniel", "Karen"]
CO_A = ["Acme", "Summit", "Harbor", "Pioneer", "Lone Star", "Cascade", "Redwood", "Bluebird", "Ironwood", "Granite",
        "Prairie", "Millrace", "Northgate", "Sunbelt", "Evergreen", "Crescent", "Highland", "Riverbend",
        "Silverline", "Copperfield", "Oakmont", "Westfield", "Eastwind", "Keystone", "Trailhead"]
CO_B = ["Supply", "Distributors", "Hardware", "Industrial", "Trading", "Wholesale", "Outfitters", "Provisions",
        "Equipment", "Materials", "Logistics", "Mercantile", "Sales", "Products", "Works"]
CO_C = ["Co", "Inc", "LLC", "Corp", "Ltd", "Group"]
CITIES = [("Dallas", "TX", "752"), ("Houston", "TX", "770"), ("Atlanta", "GA", "303"), ("Savannah", "GA", "314"),
          ("Reno", "NV", "895"), ("Las Vegas", "NV", "891"), ("Denver", "CO", "802"), ("Phoenix", "AZ", "850"),
          ("Memphis", "TN", "381"), ("Tulsa", "OK", "741"), ("Omaha", "NE", "681"), ("Boise", "ID", "837")]
STREETS = ["Main St", "Oak Ave", "Industrial Blvd", "Commerce Dr", "Market St", "Railroad Ave", "Elm St",
           "Cedar Ln", "Park Way", "Harbor Rd", "Mill St", "Airport Rd"]
ITEM_A = ["Hex Bolt", "Wing Nut", "Flat Washer", "Lock Washer", "Machine Screw", "Lag Screw", "Carriage Bolt",
          "Cotter Pin", "Anchor", "Rivet", "Threaded Rod", "Eye Bolt", "Turnbuckle", "Clevis", "Shackle",
          "Hinge", "Latch", "Bracket", "Caster", "Bearing"]
ITEM_B = ["Zinc", "Steel", "Brass", "Stainless", "Nylon", "Black Oxide", "Galvanized", "Bronze"]
ITEM_C = ["1/4in", "5/16in", "3/8in", "1/2in", "5/8in", "3/4in", "1in", "M6", "M8", "M10", "M12"]

# Malformed under LIKE '%_@_%._%'; each verified to fail by hand (no '@', nothing after '@',
# no char before '@', no '.' after '@', nothing after the last '.', '.' directly after '@').
BAD_EMAILS = ["{u}.{s}.com", "{u}@", "@{s}.com", "{u}@{s}", "{u}@{s}.", "{u}@.com", "{u} {s}.com"]


def money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def q(s):
    if s is None:
        return "NULL"
    return "'" + str(s).replace("'", "''") + "'"


def dstr(d: dt.date) -> str:
    return d.strftime("%Y%m%d")


def pad(rng, s: str) -> str:
    """Occasionally add stray leading/trailing spaces to a varchar value, for realism."""
    r = rng.random()
    if r < 0.04:
        return " " + s
    if r < 0.10:
        return s + "  "
    return s


def phone(rng) -> str:
    a, b, c = rng.randint(200, 989), rng.randint(200, 999), rng.randint(0, 9999)
    return rng.choice([f"({a}) {b}-{c:04d}", f"{a}-{b}-{c:04d}", f"{a}.{b}.{c:04d}"])


def emit_inserts(table: str, cols: list[str], rows: list[list], chunk: int = 1000) -> str:
    out = []
    for i in range(0, len(rows), chunk):
        part = rows[i:i + chunk]
        body = ",\n".join("(" + ", ".join(r) + ")" for r in part)
        out.append(f"INSERT INTO dbo.{table} ({', '.join(cols)}) VALUES\n{body};\nGO\n")
    return "".join(out)


def build():
    rng = random.Random(42)
    base = dt.date(2024, 1, 1)

    # ---------------- customers ----------------
    names: set[str] = set()

    def unique_company() -> str:
        for _ in range(1000):
            n = f"{rng.choice(CO_A)} {rng.choice(CO_B)} {rng.choice(CO_C)}"
            if n not in names:
                names.add(n)
                return n
        n = f"{rng.choice(CO_A)} {rng.choice(CO_B)} {len(names)}"
        names.add(n)
        return n

    originals = rng.sample(range(0, 200), N_DUP)
    dups = rng.sample(range(200, N_CUST), N_DUP)
    dup_of = dict(zip(dups, originals))
    taken = set(originals) | set(dups)
    rest = [i for i in range(N_CUST) if i not in taken]
    n90 = set(rng.sample(rest, N_N90))
    rest2 = [i for i in rest if i not in n90]
    badmail = set(rng.sample(rest2, N_BADMAIL))

    cust_rows: list[list] = []
    cust_info: dict[int, dict] = {}
    for i in range(N_CUST):
        no = f"C{i + 1:04d}"
        if i in dup_of:
            o = cust_info[dup_of[i]]
            name, zipc = pad(rng, o["name"].strip()), o["zip"]
            city, st = o["city"], o["st"]
        else:
            name = unique_company()
            city, st, z3 = rng.choice(CITIES)
            zipc = f"{z3}{rng.randint(0, 99):02d}"
            name = pad(rng, name)
        info = {"name": name, "zip": zipc, "city": city, "st": st}
        cust_info[i] = info
        first, last = rng.choice(FIRST), rng.choice(LAST)
        slug = "".join(ch for ch in name.strip().lower().split()[0] if ch.isalnum())
        domain = slug + ".com"
        user = f"{first[0]}{last}".lower().replace("'", "")
        if i in badmail:
            email = rng.choice(BAD_EMAILS).format(u=user, s=slug)
        elif rng.random() < 0.05 and i not in dup_of and i not in n90 and i not in originals:
            email = None
        else:
            email = f"{user}@{domain}"
        terms = "N90" if i in n90 else rng.choice(TERMS)
        opened = base - dt.timedelta(days=rng.randint(30, 3000))
        info["email"] = email
        cust_rows.append([
            q(no), q(name), q(f"{rng.randint(100, 9999)} {rng.choice(STREETS)}"),
            q(f"Suite {rng.randint(1, 400)}" if rng.random() < 0.25 else None),
            q(city), q(st), q(zipc), q(phone(rng)), q(f"{last.upper()}, {first.upper()}"),
            q(email), q(terms), money(rng.choice([0, 500000, 1000000, 2500000, 5000000, 10000000, 25000000])),
            q("N" if rng.random() < 0.06 else "Y"), q(dstr(opened)),
        ])
    cust_cols = ["CM_CUSTNO", "CM_NAME", "CM_ADDR1", "CM_ADDR2", "CM_CITY", "CM_ST", "CM_ZIP", "CM_PHONE",
                 "CM_CONTACT", "CM_EMAIL", "CM_TERMS", "CM_CRLMT", "CM_ACTIVE", "CM_OPENDT"]
    order_custs = [f"C{i + 1:04d}" for i in range(N_CUST) if i not in dup_of and i not in n90]

    # ---------------- vendors ----------------
    vend_rows = []
    vend_nos = []
    vnames: set[str] = set()
    for i in range(N_VEND):
        no = f"V{i + 1:04d}"
        vend_nos.append(no)
        while True:
            n = f"{rng.choice(CO_A)} {rng.choice(['Mills', 'Foundry', 'Fasteners', 'Metals', 'Castings', 'Forge'])} {rng.choice(CO_C)}"
            if n not in vnames:
                vnames.add(n)
                break
        city, st, z3 = rng.choice(CITIES)
        vend_rows.append([q(no), q(pad(rng, n)), q(f"{rng.randint(100, 9999)} {rng.choice(STREETS)}"), q(city),
                          q(st), q(f"{z3}{rng.randint(0, 99):02d}"), q(phone(rng)),
                          q(rng.choice(TERMS)), q("N" if rng.random() < 0.05 else "Y")])
    vend_cols = ["VM_VENDNO", "VM_NAME", "VM_ADDR1", "VM_CITY", "VM_ST", "VM_ZIP", "VM_PHONE", "VM_TERMS", "VM_ACTIVE"]

    # ---------------- items ----------------
    pk6 = set(rng.sample(range(N_ITEMS), N_PK6))
    pool = [i for i in range(N_ITEMS) if i not in pk6]
    inactive_stock = set(rng.sample(pool, N_INACTIVE_STOCK))
    pool2 = [i for i in pool if i not in inactive_stock]
    inactive_nostock = set(rng.sample(pool2, N_INACTIVE_NOSTOCK))
    items = []
    item_rows = []
    for i in range(N_ITEMS):
        sku = f"SKU-{i + 1:05d}"
        uom = "PK6" if i in pk6 else rng.choice(UOMS)
        cost = rng.randint(5, 40000)  # hundredths of a cent*100 -> 4dp below
        price = max(1, int(cost * rng.uniform(1.25, 1.9)))
        active = "N" if (i in inactive_stock or i in inactive_nostock) else "Y"
        desc = f"{rng.choice(ITEM_A)} {rng.choice(ITEM_B)} {rng.choice(ITEM_C)}"
        items.append({"sku": sku, "uom": uom, "price": price, "cost": cost, "active": active, "i": i})
        item_rows.append([q(sku), q(pad(rng, desc)), q(uom), f"{cost / 100:.4f}",
                          money(price), q(rng.choice(vend_nos)), q(active),
                          f"{rng.randint(50, 80000) / 1000:.3f}"])
    item_cols = ["IM_ITEMNO", "IM_DESC", "IM_UOM", "IM_COST", "IM_PRICE", "IM_VENDNO", "IM_ACTIVE", "IM_WEIGHT"]
    line_items = [it for it in items if it["uom"] != "PK6" and it["active"] == "Y"]

    # ---------------- sales orders ----------------
    rejected = rng.sample(range(N_SO), N_SO_H + N_SO_BADDATE)
    hold = set(rejected[:N_SO_H])
    baddate = {idx: ("00000000" if n % 2 == 0 else "20231345") for n, idx in enumerate(rejected[N_SO_H:])}
    soh_rows, sod_rows = [], []
    so_lines = 0
    rej_lines = 0
    for idx in range(N_SO):
        ordno = 50001 + idx
        cust = rng.choice(order_custs)
        od = base + dt.timedelta(days=rng.randint(0, 1000))
        sd = od + dt.timedelta(days=rng.randint(1, 20))
        if idx in baddate:
            orddt = baddate[idx]
        else:
            orddt = dstr(od)
        stat = "H" if idx in hold else rng.choices(STATUSES, STATUS_W)[0]
        soh_rows.append([str(ordno), q(cust), q(orddt), q(dstr(sd)), q(stat), q(rng.choice(SHIPS)),
                         q(rng.choice(WHSES)), q(f"PO-{rng.randint(100000, 999999)}" if rng.random() < 0.7 else None)])
        nlines = 2 if (idx in hold or idx in baddate) else rng.randint(2, 5)
        for ln, it in enumerate(rng.sample(line_items, nlines), start=1):
            qty = rng.choice([1, 2, 3, 5, 6, 10, 12, 24, 25, 50, rng.randint(1, 100)])
            price = max(1, int(it["price"] * rng.uniform(0.9, 1.1)))
            sod_rows.append([str(ordno), str(ln), q(it["sku"]), f"{qty}.000", q(it["uom"]), money(price)])
        so_lines += nlines
        if idx in hold or idx in baddate:
            rej_lines += nlines
    for k in range(N_ORPHAN):
        it = rng.choice(line_items)
        sod_rows.append([str(90001 + k), "1", q(it["sku"]), f"{rng.randint(1, 20)}.000", q(it["uom"]), money(it["price"])])
    so_lines_total = so_lines + N_ORPHAN
    soh_cols = ["SH_ORDNO", "SH_CUSTNO", "SH_ORDDT", "SH_SHIPDT", "SH_STAT", "SH_SHIPVIA", "SH_WHSE", "SH_PONUM"]
    sod_cols = ["SD_ORDNO", "SD_LINE", "SD_ITEMNO", "SD_QTY", "SD_UOM", "SD_PRICE"]

    # ---------------- purchase orders ----------------
    poh_rows, pod_rows = [], []
    for idx in range(N_PO):
        pono = 7001 + idx
        od = base + dt.timedelta(days=rng.randint(0, 1000))
        poh_rows.append([str(pono), q(rng.choice(vend_nos)), q(dstr(od)), q(rng.choices(STATUSES, STATUS_W)[0]),
                         q(rng.choice(WHSES))])
        for ln, it in enumerate(rng.sample(line_items, rng.randint(2, 5)), start=1):
            pod_rows.append([str(pono), str(ln), q(it["sku"]), f"{rng.randint(1, 500)}.000",
                             f"{it['cost'] / 100:.4f}"])
    poh_cols = ["PH_PONO", "PH_VENDNO", "PH_ORDDT", "PH_STAT", "PH_WHSE"]
    pod_cols = ["PD_PONO", "PD_LINE", "PD_ITEMNO", "PD_QTY", "PD_COST"]

    # ---------------- inventory ----------------
    invbal = {}  # (sku, whse) -> (qty_thousandths, date)
    for it in items:
        if it["uom"] == "PK6":
            continue
        if it["i"] in inactive_stock:
            whs = [rng.choice(WHSES)]
        elif it["i"] in inactive_nostock:
            continue
        elif rng.random() < 0.6:
            whs = rng.sample(WHSES, rng.randint(1, 2))
        else:
            continue
        for w in whs:
            invbal[(it["sku"], w)] = (rng.randint(1, 5000) * 1000 if rng.random() < 0.8 else rng.randint(1, 500000),
                                      base + dt.timedelta(days=rng.randint(700, 1050)))
    inv_keys = sorted(invbal)
    inv_rows = [[q(k[0]), q(k[1]), f"{invbal[k][0] // 1000}.{invbal[k][0] % 1000:03d}", q(dstr(invbal[k][1]))]
                for k in inv_keys]
    inv_cols = ["IB_ITEMNO", "IB_WHSE", "IB_ONHAND", "IB_LASTCNT"]

    # ---------------- CSV ----------------
    inactive_keys = [k for k in inv_keys if int(k[0][4:]) - 1 in inactive_stock]
    other_keys = [k for k in inv_keys if int(k[0][4:]) - 1 not in inactive_stock]
    chosen = inactive_keys + rng.sample(other_keys, 700)
    neg_pool = [k for k in chosen if int(k[0][4:]) - 1 not in inactive_stock]
    neg = set(rng.sample(neg_pool, N_CSV_NEG))
    csv_rows = []
    for k in chosen:
        d = invbal[k][1] + dt.timedelta(days=rng.randint(0, 30))
        qty = invbal[k][0] / 1000
        # CSV counts differ slightly from the system balance
        qty = max(0, qty + rng.choice([0, 0, 0, -2, 3, 5, -1]))
        if k in neg:
            qty = -rng.randint(1, 25)
        dtext = d.strftime("%Y-%m-%d") if rng.random() < 0.5 else d.strftime("%m/%d/%Y")
        csv_rows.append([WHSE_NAMES[k[1]], k[0], f"{qty:g}", dtext])
    for n in range(N_CSV_UNKNOWN):
        d = base + dt.timedelta(days=rng.randint(900, 1090))
        csv_rows.append([WHSE_NAMES[rng.choice(WHSES)], f"SKU-9{n + 1:04d}", str(rng.randint(1, 200)),
                         d.strftime("%Y-%m-%d")])
    rng.shuffle(csv_rows)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["Warehouse", "Item #", "On Hand Qty", "Last Count Date"])
    w.writerows(csv_rows)
    csv_bytes = b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")

    # ---------------- SQL ----------------
    code_rows = [[q(t), q(c), q(d), q("Y")] for t, lst in CODES.items() for c, d in lst]
    sql = ["-- Trident ERP v4 seed data. Generated by db/seedgen/generate.py (seed 42); do not edit.\n"]
    sql.append(emit_inserts("CODES", ["CD_TYPE", "CD_CODE", "CD_DESC", "CD_ACTIVE"], code_rows))
    sql.append(emit_inserts("CUSTMAST", cust_cols, cust_rows))
    sql.append(emit_inserts("VENDMAST", vend_cols, vend_rows))
    sql.append(emit_inserts("ITEMMAST", item_cols, item_rows))
    sql.append(emit_inserts("SOHDR", soh_cols, soh_rows))
    sql.append(emit_inserts("SODTL", sod_cols, sod_rows))
    sql.append(emit_inserts("POHDR", poh_cols, poh_rows))
    sql.append(emit_inserts("PODTL", pod_cols, pod_rows))
    sql.append(emit_inserts("INVBAL", inv_cols, inv_rows))

    manifest = {
        "customers_total": N_CUST,
        "customers_duplicate": N_DUP,
        "customers_unmapped_terms": N_N90,
        "customers_bad_email": N_BADMAIL,
        "vendors_total": N_VEND,
        "items_total": N_ITEMS,
        "items_unmapped_uom": N_PK6,
        "items_inactive_with_stock": N_INACTIVE_STOCK,
        "so_headers_total": N_SO,
        "so_headers_unmapped_status": N_SO_H,
        "so_headers_bad_date": N_SO_BADDATE,
        "so_lines_total": len(sod_rows),
        "so_lines_of_rejected_headers": rej_lines,
        "so_lines_orphan": N_ORPHAN,
        "po_headers_total": N_PO,
        "po_lines_total": len(pod_rows),
        "invbal_rows": len(inv_rows),
        "csv_inventory_rows": len(csv_rows),
        "csv_inventory_unknown_sku": N_CSV_UNKNOWN,
        "csv_inventory_negative_qty": N_CSV_NEG,
    }
    assert so_lines_total == len(sod_rows)
    return "".join(sql), manifest, csv_bytes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent))
    out = Path(ap.parse_args().out)
    sql, manifest, csv_bytes = build()
    (out / "trident").mkdir(parents=True, exist_ok=True)
    (out / "csv").mkdir(parents=True, exist_ok=True)
    with open(out / "trident" / "02_seed.sql", "w", encoding="utf-8", newline="\n") as f:
        f.write(sql)
    with open(out / "trident" / "seed_manifest.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
    (out / "csv" / "warehouse_counts.csv").write_bytes(csv_bytes)


if __name__ == "__main__":
    main()
