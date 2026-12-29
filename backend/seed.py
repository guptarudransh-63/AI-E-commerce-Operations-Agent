"""Idempotent demo data seeder for AI E-commerce Operations Control Tower.

Run manually with:
    python -m backend.seed
All generated records are explicitly marked with is_demo=True.
"""

from __future__ import annotations

import logging
import random
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import init_db, session_scope
from backend.models import (
    CustomerOrder,
    CustomerReview,
    EmailDraft,
    InventoryMovement,
    OrderItem,
    Product,
    PurchaseOrder,
    PurchaseOrderItem,
    Supplier,
)
from backend.services.audit_service import log_audit_event
from backend.services.review_service import analyze_review_text

logger = logging.getLogger(__name__)

DEMO_SUPPLIERS = [
    {
        "code": "SUP-APX",
        "name": "Apex Electronics Co.",
        "contact_name": "Marcus Chen",
        "contact_email": "supply@apexelectronics.example.com",
        "phone": "+1-415-555-0101",
        "country": "USA",
        "category_focus": "Electronics",
        "lead_time_days": 8,
        "payment_terms": "Net 30",
        "reliability_score": 93.0,
        "notes": "Primary electronics vendor with strong QC and predictable freight windows.",
    },
    {
        "code": "SUP-NVO",
        "name": "NovaPulse Tech Ltd.",
        "contact_name": "Lina Patel",
        "contact_email": "orders@novapulsetech.example.com",
        "phone": "+1-650-555-0142",
        "country": "Taiwan",
        "category_focus": "Audio",
        "lead_time_days": 14,
        "payment_terms": "Net 45",
        "reliability_score": 61.0,
        "notes": "Watchlist vendor: frequent customs delays and recent battery cell complaints.",
    },
    {
        "code": "SUP-URV",
        "name": "UrbanVibe Apparel",
        "contact_name": "Elena Morales",
        "contact_email": "wholesale@urbanvibe.example.com",
        "phone": "+1-212-555-0177",
        "country": "Mexico",
        "category_focus": "Apparel",
        "lead_time_days": 7,
        "payment_terms": "Net 30",
        "reliability_score": 89.0,
        "notes": "Reliable near-shore apparel supplier; check sizing spec consistency on outerwear.",
    },
    {
        "code": "SUP-KNT",
        "name": "Kinetic Home & Living",
        "contact_name": "David Brooks",
        "contact_email": "ops@kinetichome.example.com",
        "phone": "+1-312-555-0188",
        "country": "USA",
        "category_focus": "Smart Home",
        "lead_time_days": 11,
        "payment_terms": "Net 30",
        "reliability_score": 76.0,
        "notes": "Moderate reliability; occasional packaging damage on fragile lamp shipments.",
    },
    {
        "code": "SUP-VTR",
        "name": "Verterra Outdoor Gear",
        "contact_name": "Henrik Lind",
        "contact_email": "fulfillment@verterra.example.com",
        "phone": "+1-503-555-0194",
        "country": "Vietnam",
        "category_focus": "Footwear",
        "lead_time_days": 15,
        "payment_terms": "Net 60",
        "reliability_score": 65.0,
        "notes": "Elevated delay risk on peak-season orders; extended port clearance times.",
    },
    {
        "code": "SUP-SOL",
        "name": "Solace Kitchen Studio",
        "contact_name": "Nadia Okafor",
        "contact_email": "partners@solacekitchen.example.com",
        "phone": "+1-512-555-0123",
        "country": "Canada",
        "category_focus": "Kitchen",
        "lead_time_days": 6,
        "payment_terms": "Net 15",
        "reliability_score": 95.0,
        "notes": "Top-performing supplier with lowest defect rate and early deliveries.",
    },
]

# Tuple fields:
# (sku, name, category, supplier_code, cost, price, stock, reserved, moq, pack, base_daily_demand, trend_slope, days_active, profile)
DEMO_PRODUCTS = [
    # Electronics (SUP-APX)
    ("EL-1001", "ProBook 65W GaN USB-C Charger", "Electronics", "SUP-APX", 18.0, 44.99, 24, 14, 40, 10, 5.2, 0.035, 100, "critical_surge"),
    ("EL-1002", "UltraLink 8-in-1 Thunderbolt Hub", "Electronics", "SUP-APX", 34.0, 89.99, 140, 18, 25, 5, 3.8, 0.015, 100, "healthy"),
    ("EL-1003", "MagCharge 15W Desk Pad", "Electronics", "SUP-APX", 16.5, 42.00, 32, 12, 30, 10, 3.4, 0.02, 100, "low_stock"),
    ("EL-1004", "4K StreamCam Pro Webcam", "Electronics", "SUP-APX", 48.0, 119.00, 72, 9, 20, 5, 2.4, 0.01, 100, "healthy"),
    ("EL-1005", "Ergonomic Vertical Wireless Mouse", "Electronics", "SUP-APX", 21.0, 54.99, 185, 8, 30, 10, 2.9, 0.0, 100, "healthy"),
    ("EL-1006", "Mechanical Compact 75% Keyboard", "Electronics", "SUP-APX", 46.0, 124.00, 58, 11, 20, 4, 2.6, 0.025, 100, "surge"),
    # Audio (SUP-NVO - delayed supplier & battery complaint hotspot)
    ("AU-2001", "AeroBuds ANC Wireless Earbuds", "Audio", "SUP-NVO", 28.0, 79.99, 19, 11, 50, 10, 6.0, 0.04, 100, "critical_battery"),
    ("AU-2002", "StudioPulse Over-Ear Headphones", "Audio", "SUP-NVO", 52.0, 149.00, 28, 10, 25, 5, 3.5, 0.02, 100, "low_battery"),
    ("AU-2003", "SoundBar Mini Bluetooth Speaker", "Audio", "SUP-NVO", 26.0, 69.99, 95, 12, 30, 6, 3.2, 0.005, 100, "battery_issues"),
    ("AU-2004", "PodMic USB Condenser Microphone", "Audio", "SUP-NVO", 38.0, 99.00, 62, 6, 20, 5, 1.9, 0.01, 100, "healthy"),
    ("AU-2005", "NoiseGuard Kids Headphones", "Audio", "SUP-NVO", 14.0, 36.99, 210, 4, 40, 10, 0.45, -0.003, 100, "slow_mover"),
    ("AU-2006", "Spatial Audio Conference Puck", "Audio", "SUP-NVO", 31.0, 84.99, 55, 5, 25, 5, 2.2, 0.03, 7, "cold_start"),
    # Smart Home (SUP-KNT - packaging damage hotspot)
    ("SH-3001", "HaloGlow Smart Ambient Lamp", "Smart Home", "SUP-KNT", 22.0, 59.99, 26, 8, 30, 6, 4.1, 0.025, 100, "low_packaging"),
    ("SH-3002", "Guardian 2K Indoor WiFi Camera", "Smart Home", "SUP-KNT", 29.0, 74.99, 104, 15, 25, 5, 3.6, 0.012, 100, "healthy"),
    ("SH-3003", "EcoSense Smart Thermostat", "Smart Home", "SUP-KNT", 58.0, 149.99, 44, 6, 15, 5, 1.8, 0.018, 100, "healthy"),
    ("SH-3004", "LumiStrip RGBIC 5m LED Kit", "Smart Home", "SUP-KNT", 15.0, 39.99, 195, 14, 40, 10, 4.2, 0.01, 100, "packaging_issues"),
    ("SH-3005", "AirPure HEPA Compact Purifier", "Smart Home", "SUP-KNT", 49.0, 129.00, 18, 9, 20, 4, 3.3, 0.03, 100, "critical_surge"),
    ("SH-3006", "SmartPlug Energy Monitor 4-Pack", "Smart Home", "SUP-KNT", 19.0, 49.99, 240, 8, 30, 10, 0.55, -0.002, 100, "slow_mover"),
    # Apparel (SUP-URV - sizing hotspot)
    ("AP-4001", "Merino Tech Performance Tee", "Apparel", "SUP-URV", 14.5, 42.00, 48, 16, 40, 10, 4.8, 0.015, 100, "sizing_issues"),
    ("AP-4002", "StormShell All-Weather Jacket", "Apparel", "SUP-URV", 44.0, 128.00, 22, 10, 20, 5, 3.0, 0.035, 100, "low_sizing"),
    ("AP-4003", "CloudKnit Lounge Hoodie", "Apparel", "SUP-URV", 25.0, 74.00, 118, 15, 30, 6, 3.9, 0.02, 100, "healthy"),
    ("AP-4004", "FlexStride Commuter Joggers", "Apparel", "SUP-URV", 23.0, 68.00, 84, 12, 30, 6, 3.1, 0.01, 100, "sizing_issues"),
    ("AP-4005", "Thermal Base Layer Leggings", "Apparel", "SUP-URV", 16.0, 46.00, 190, 6, 40, 10, 0.5, -0.001, 100, "slow_mover"),
    ("AP-4006", "Alpine Zip Fleece Pullover", "Apparel", "SUP-URV", 27.0, 79.00, 60, 8, 25, 5, 2.5, 0.025, 8, "cold_start"),
    # Footwear & Outdoor (SUP-VTR - delayed supplier & durability hotspot)
    ("FW-5001", "TrailGrip Waterproof Hiking Boot", "Footwear", "SUP-VTR", 54.0, 148.00, 16, 8, 20, 4, 2.8, 0.03, 100, "critical_durability"),
    ("FW-5002", "AeroRun Cushion Sneaker", "Footwear", "SUP-VTR", 41.0, 118.00, 34, 14, 25, 5, 4.4, 0.022, 100, "low_sizing"),
    ("FW-5003", "Summit 32L Daypack Backpack", "Accessories", "SUP-VTR", 33.0, 92.00, 42, 7, 20, 5, 2.5, 0.015, 100, "durability_issues"),
    ("FW-5004", "Insulated Camp Flask 1L", "Accessories", "SUP-VTR", 12.0, 34.00, 130, 9, 40, 10, 2.9, 0.008, 100, "healthy"),
    ("FW-5005", "Ultralight Folding Trek Poles", "Fitness", "SUP-VTR", 24.0, 64.00, 165, 3, 25, 5, 0.4, -0.002, 100, "slow_mover"),
    ("FW-5006", "All-Terrain Recovery Slide", "Footwear", "SUP-VTR", 15.0, 44.00, 76, 8, 30, 6, 2.1, 0.005, 100, "healthy"),
    # Kitchen (SUP-SOL - top supplier)
    ("KT-6001", "Precision Burr Coffee Grinder", "Kitchen", "SUP-SOL", 42.0, 112.00, 68, 10, 20, 4, 3.3, 0.022, 100, "surge"),
    ("KT-6002", "Gooseneck Temperature Kettle", "Kitchen", "SUP-SOL", 31.0, 84.00, 29, 9, 24, 6, 3.5, 0.018, 100, "low_stock"),
    ("KT-6003", "Cast Iron Dutch Oven 5Qt", "Kitchen", "SUP-SOL", 46.0, 129.00, 54, 6, 15, 3, 1.9, 0.01, 100, "healthy"),
    ("KT-6004", "Chef's Carbon Steel Knife 8in", "Kitchen", "SUP-SOL", 28.0, 79.00, 92, 5, 20, 5, 2.2, 0.006, 100, "healthy"),
    ("KT-6005", "Vacuum Glass Food Container Set", "Kitchen", "SUP-SOL", 19.0, 52.00, 114, 8, 30, 6, 2.7, 0.01, 100, "healthy"),
    ("KT-6006", "Smart Digital Kitchen Scale", "Kitchen", "SUP-SOL", 13.5, 36.00, 160, 7, 30, 10, 2.3, 0.005, 100, "healthy"),
]

CUSTOMER_NAMES = [
    "Ava Johnson", "Liam Nguyen", "Sophia Martinez", "Noah Kim", "Mia Patel",
    "Ethan Wright", "Isabella Clark", "Lucas Rivera", "Amelia Scott", "Oliver Adams",
    "Harper Turner", "Elijah Baker", "Evelyn Hall", "James Allen", "Charlotte Young",
    "Benjamin King", "Abigail Hill", "Henry Green", "Emily Nelson", "Sebastian Cruz",
    "Priya Sharma", "Daniel Foster", "Grace Simmons", "Mateo Diaz", "Chloe Bennett",
]

REGIONS = ["North America", "Europe", "Asia-Pacific", "Canada"]
CARRIERS = ["UPS", "FedEx", "DHL Express", "USPS Priority"]

POSITIVE_TEMPLATES = [
    ("Exceeds expectations", "Really solid build quality and super fast shipping. Love this product and would definitely recommend it."),
    ("Great daily driver", "Excellent value for the price. Works smoothly right out of the box and feels very reliable."),
    ("Fantastic purchase", "Best upgrade I made this year. Quality craftsmanship, prompt delivery, and sleek design."),
    ("Very happy customer", "Perfect fit and finish. Impressive performance and zero hassle from ordering to delivery."),
    ("Sturdy and well-made", "Super happy with the durability and crisp design. Happy to buy from this store again."),
]

COMPLAINT_TEMPLATES = {
    "battery_issues": [
        ("Battery drains too fast", "Battery life is terrible—it dies fast after barely two hours and won't hold charge overnight."),
        ("Charging failure after 1 week", "The charger stopped working and the unit gets overheating while charging. Very disappointing battery issue."),
        ("Dead battery out of the box", "Won't turn on consistently and the battery died within days. Needs a refund."),
    ],
    "packaging_damage": [
        ("Arrived in a crushed box", "Poorly packed with no bubble wrap. The box was crushed and dented, leaving the item scratched on arrival."),
        ("Damaged packaging", "Ripped and unsealed package on delivery. Product arrived cracked from rough handling."),
        ("Broken box and scuff marks", "Packaging damage ruined what could have been a great gift. Broken box and dented corners."),
    ],
    "product_durability": [
        ("Broke after two weeks", "Very flimsy material—the handle snapped and parts fell apart after light use. Poor durability."),
        ("Stitching and zipper broke", "Cheap build quality. The zipper broke and seams started peeling within a month. Defective item."),
        ("Stopped working early", "Product malfunction after normal use. Feels fragile and unacceptable for this price."),
    ],
    "delivery_delays": [
        ("Delivery arrived very late", "Shipping took forever—arrived late by 9 days with missing tracking updates from the carrier."),
        ("Severe shipping delay", "Delayed shipment missed our event completely. Very slow delivery and frustrating carrier experience."),
        ("Lost then delayed package", "Package showed delayed for two weeks before finally arriving. Unacceptable delivery delay."),
    ],
    "sizing_fitting": [
        ("Runs way too small", "The sizing is completely off and the size chart is inaccurate. Too tight across the shoulders—wrong size fit."),
        ("Uncomfortable narrow fit", "Fits too small and narrow compared to other brands. Returning for a larger size."),
        ("Way too loose and long", "Runs large and bulky. Awkward fitting around the waist and too long in length."),
    ],
}


def seed_demo_data(db: Session | None = None) -> dict[str, int]:
    """Seed realistic, repeatable, idempotent demo data into the database."""
    if db is None:
        init_db()
        with session_scope() as session:
            return _seed_within_session(session)
    return _seed_within_session(db)


def _seed_within_session(db: Session) -> dict[str, int]:
    rng = random.Random(42)
    now = datetime.now(timezone.utc)
    today = now.date()

    created = {
        "suppliers": 0,
        "products": 0,
        "purchase_orders": 0,
        "customer_orders": 0,
        "inventory_movements": 0,
        "reviews": 0,
        "email_drafts": 0,
    }

    # 1. Suppliers
    supplier_map: dict[str, Supplier] = {}
    for s_data in DEMO_SUPPLIERS:
        existing = db.execute(select(Supplier).where(Supplier.code == s_data["code"])).scalar_one_or_none()
        if existing is None:
            supplier = Supplier(**s_data, is_active=True, is_demo=True)
            db.add(supplier)
            db.flush()
            supplier_map[supplier.code] = supplier
            created["suppliers"] += 1
        else:
            supplier_map[existing.code] = existing

    # 2. Products
    product_map: dict[str, Product] = {}
    product_meta: dict[str, tuple] = {}
    for row in DEMO_PRODUCTS:
        (sku, name, category, sup_code, cost, price, stock, reserved, moq, pack, base_d, slope, days_active, profile) = row
        product_meta[sku] = row
        existing = db.execute(select(Product).where(Product.sku == sku)).scalar_one_or_none()
        if existing is None:
            sup = supplier_map[sup_code]
            safety = max(4, int(round(base_d * 0.45 * (sup.lead_time_days ** 0.5) * 1.65)))
            reorder_lvl = max(moq, int(round(base_d * sup.lead_time_days + safety)))
            product = Product(
                sku=sku,
                name=name,
                category=category,
                supplier_id=sup.id,
                unit_cost=cost,
                unit_price=price,
                current_stock=stock,
                reserved_stock=reserved,
                reorder_level=reorder_lvl,
                safety_stock=safety,
                min_order_qty=moq,
                pack_multiple=pack,
                target_days_of_cover=30,
                launch_date=today - timedelta(days=days_active),
                is_active=True,
                is_demo=True,
            )
            db.add(product)
            db.flush()
            product_map[sku] = product
            created["products"] += 1
        else:
            product_map[sku] = existing

    # 3. Purchase Orders (historical received for reliability stats + active incoming + delayed)
    po_specs = [
        # (po_number, sup_code, status, days_ago_ordered, lead_expected, days_delay_actual, items_list, notes)
        ("PO-2026-1001", "SUP-APX", "RECEIVED", 78, 8, -1, [("EL-1001", 80), ("EL-1002", 40)], "Early Q4 restock received cleanly."),
        ("PO-2026-1002", "SUP-APX", "RECEIVED", 46, 8, 0, [("EL-1003", 60), ("EL-1004", 35)], "On-time delivery, full QC pass."),
        ("PO-2026-1003", "SUP-APX", "RECEIVED", 22, 8, 1, [("EL-1005", 50), ("EL-1006", 32)], "Minor 1-day weather delay."),
        ("PO-2026-1004", "SUP-NVO", "RECEIVED", 82, 14, 7, [("AU-2001", 100), ("AU-2002", 50)], "Delayed at port clearance (+7d)."),
        ("PO-2026-1005", "SUP-NVO", "RECEIVED", 51, 14, 9, [("AU-2003", 60), ("AU-2004", 35)], "Late arrival (+9d); 2 damaged outer cartons."),
        ("PO-2026-1006", "SUP-NVO", "DELAYED", 24, 14, None, [("AU-2001", 60), ("AU-2002", 30)], "OVERDUE: Supplier cites battery cell QA hold."),
        ("PO-2026-1007", "SUP-URV", "RECEIVED", 70, 7, 0, [("AP-4001", 90), ("AP-4003", 60)], "On-time apparel replenishment."),
        ("PO-2026-1008", "SUP-URV", "RECEIVED", 35, 7, 1, [("AP-4002", 45), ("AP-4004", 54)], "Delivered 1 day past ETA."),
        ("PO-2026-1009", "SUP-URV", "IN_TRANSIT", 4, 7, None, [("AP-4002", 25)], "Active shipment cleared customs."),
        ("PO-2026-1010", "SUP-KNT", "RECEIVED", 66, 11, 3, [("SH-3001", 60), ("SH-3002", 45)], "3 days late; carrier rerouted."),
        ("PO-2026-1011", "SUP-KNT", "RECEIVED", 32, 11, 0, [("SH-3003", 30), ("SH-3004", 80)], "Delivered on schedule."),
        ("PO-2026-1012", "SUP-KNT", "IN_TRANSIT", 6, 11, None, [("SH-3001", 30)], "Scheduled inbound replenishment."),
        ("PO-2026-1013", "SUP-VTR", "RECEIVED", 76, 15, 6, [("FW-5001", 40), ("FW-5002", 60)], "Port congestion delayed shipment by 6 days."),
        ("PO-2026-1014", "SUP-VTR", "DELAYED", 22, 15, None, [("FW-5001", 28), ("FW-5003", 25)], "OVERDUE: Awaiting carrier vessel reassignment."),
        ("PO-2026-1015", "SUP-SOL", "RECEIVED", 60, 6, -1, [("KT-6001", 40), ("KT-6002", 48)], "Delivered 1 day early; zero defects."),
        ("PO-2026-1016", "SUP-SOL", "RECEIVED", 28, 6, 0, [("KT-6003", 24), ("KT-6004", 40)], "On-time delivery."),
        ("PO-2026-1017", "SUP-SOL", "ORDERED", 2, 6, None, [("KT-6002", 30)], "Confirmed by supplier; packing in progress."),
        ("PO-2026-1018", "SUP-APX", "PENDING_APPROVAL", 0, 8, None, [("EL-1001", 120)], "Awaiting manager approval before release."),
    ]
    for po_num, sup_code, status, days_ago, lead_exp, delay_act, items_list, notes in po_specs:
        if db.execute(select(PurchaseOrder).where(PurchaseOrder.po_number == po_num)).scalar_one_or_none():
            continue
        sup = supplier_map[sup_code]
        ord_date = today - timedelta(days=days_ago)
        exp_date = ord_date + timedelta(days=lead_exp)
        rec_date = None
        if status == "RECEIVED" and delay_act is not None:
            rec_date = exp_date + timedelta(days=delay_act)
        elif status == "DELAYED":
            exp_date = today - timedelta(days=max(3, days_ago - lead_exp))

        total = 0.0
        po = PurchaseOrder(
            po_number=po_num,
            supplier_id=sup.id,
            status=status,
            order_date=ord_date,
            expected_date=exp_date,
            received_date=rec_date,
            total_amount=0.0,
            requested_by="ops_planner",
            approved_by="ops_manager" if status not in {"DRAFT", "PENDING_APPROVAL"} else None,
            approved_at=(now - timedelta(days=days_ago)) if status not in {"DRAFT", "PENDING_APPROVAL"} else None,
            notes=notes,
            is_demo=True,
        )
        db.add(po)
        db.flush()
        for sku, qty in items_list:
            p = product_map[sku]
            line_tot = round(qty * p.unit_cost, 2)
            total += line_tot
            db.add(
                PurchaseOrderItem(
                    purchase_order_id=po.id,
                    product_id=p.id,
                    quantity_ordered=qty,
                    quantity_received=qty if status == "RECEIVED" else 0,
                    unit_cost=p.unit_cost,
                    line_total=line_tot,
                )
            )
        po.total_amount = round(total, 2)
        created["purchase_orders"] += 1

    # 4. Historical Orders (100 days of realistic daily demand) — skip if demo orders already exist
    existing_demo_orders = db.execute(
        select(func.count(CustomerOrder.id)).where(CustomerOrder.is_demo.is_(True))
    ).scalar_one()

    if existing_demo_orders == 0:
        order_seq = 10000
        # Build 95 days of fulfilled historical orders
        for days_ago in range(95, 2, -1):
            day_dt = now - timedelta(days=days_ago)
            dow = day_dt.weekday()
            weekend_boost = 1.28 if dow in (4, 5, 6) else 1.0
            age_progress = 95 - days_ago  # 0..92

            # Generate 5 to 9 multi-line orders per day so every SKU gets rich daily demand
            orders_today = int(round(rng.randint(6, 9) * weekend_boost))
            for _ in range(orders_today):
                order_seq += 1
                ord_time = day_dt.replace(
                    hour=rng.randint(7, 22),
                    minute=rng.randint(0, 59),
                    second=rng.randint(0, 59),
                    microsecond=0,
                )
                num_items = rng.randint(1, 4)
                eligible_skus = [
                    sku
                    for sku, row in product_meta.items()
                    if days_ago <= row[12]  # respect cold-start launch dates
                ]
                chosen_skus = rng.sample(eligible_skus, k=min(num_items, len(eligible_skus)))

                # Favor faster-moving / trending SKUs with higher quantities
                ship_hours = rng.randint(8, 30)
                transit_days = rng.randint(2, 5)
                shipped_at = ord_time + timedelta(hours=ship_hours)
                edd = shipped_at + timedelta(days=transit_days + 1)
                delivered_at = shipped_at + timedelta(days=transit_days)
                if delivered_at > now - timedelta(hours=2):
                    fulfillment_status = "IN_TRANSIT"
                    delivered_at = None
                else:
                    fulfillment_status = "DELIVERED"

                order = CustomerOrder(
                    order_number=f"ORD-{order_seq}",
                    customer_name=rng.choice(CUSTOMER_NAMES),
                    customer_email=f"customer{order_seq}@example.com",
                    region=rng.choice(REGIONS),
                    payment_status="PAID",
                    fulfillment_status=fulfillment_status,
                    carrier=rng.choice(CARRIERS),
                    tracking_id=f"TRK-{order_seq}-{rng.randint(100, 999)}",
                    ordered_at=ord_time,
                    shipped_at=shipped_at,
                    expected_delivery_date=edd,
                    delivered_at=delivered_at,
                    total_amount=0.0,
                    is_demo=True,
                )
                db.add(order)
                db.flush()

                total_amt = 0.0
                for sku in chosen_skus:
                    p = product_map[sku]
                    row = product_meta[sku]
                    base_d, slope = row[10], row[11]
                    trend_factor = max(0.4, 1.0 + slope * (age_progress / 30.0) * 10.0)
                    qty = max(1, int(round(rng.expovariate(1.0 / max(0.6, base_d * 0.55 * trend_factor)))))
                    qty = min(qty, 8)
                    lt = round(qty * p.unit_price, 2)
                    total_amt += lt
                    db.add(
                        OrderItem(
                            order_id=order.id,
                            product_id=p.id,
                            quantity=qty,
                            unit_price=p.unit_price,
                            line_total=lt,
                        )
                    )
                order.total_amount = round(total_amt, 2)
                created["customer_orders"] += 1

        # Explicit Operational Exception Showcase Orders
        exception_orders = [
            # Failed payments
            ("ORD-EXC-9001", "FAILED", "CANCELLED", 20, None, None, "Card authorization declined by issuing bank.", [("EL-1001", 2)]),
            ("ORD-EXC-9002", "FAILED", "UNFULFILLED", 8, None, None, "3DS payment verification failed; awaiting retry.", [("AU-2001", 1), ("EL-1003", 1)]),
            ("ORD-EXC-9003", "FAILED", "UNFULFILLED", 3, None, None, "Insufficient funds reported by gateway.", [("FW-5001", 1)]),
            # Paid > 48h unfulfilled
            ("ORD-EXC-9004", "PAID", "UNFULFILLED", 96, None, None, "Pick ticket stalled in warehouse queue.", [("SH-3005", 1), ("EL-1006", 1)]),
            ("ORD-EXC-9005", "PAID", "PROCESSING", 74, None, None, "Awaiting stock allocation from Zone B.", [("AU-2002", 2)]),
            ("ORD-EXC-9006", "PAID", "UNFULFILLED", 62, None, None, "Label printer outage delayed packing.", [("KT-6002", 2)]),
            ("ORD-EXC-9007", "PAID", "PROCESSING", 55, None, None, "Manual fraud review cleared; pending dispatch.", [("AP-4002", 1)]),
            # Missing tracking IDs on shipped/in-transit orders
            ("ORD-EXC-9008", "PAID", "SHIPPED", 80, None, 24, "Carrier manifest uploaded without tracking number.", [("EL-1002", 1)]),
            ("ORD-EXC-9009", "PAID", "IN_TRANSIT", 110, None, 60, "Tracking reference missing from 3PL webhook.", [("SH-3001", 2)]),
            # Delayed shipments & past expected delivery date
            ("ORD-EXC-9010", "PAID", "IN_TRANSIT", 260, "TRK-DLY-8812", 210, "Held at regional sort hub due to severe weather.", [("FW-5002", 1)]),
            ("ORD-EXC-9011", "PAID", "IN_TRANSIT", 230, "TRK-DLY-8844", 180, "Missed carrier connection; ETA slipped by 4 days.", [("AP-4001", 3)]),
            # Delivery exceptions
            ("ORD-EXC-9012", "PAID", "EXCEPTION", 160, "TRK-EXC-7710", 120, "Recipient address incomplete — carrier action needed.", [("KT-6001", 1)]),
            ("ORD-EXC-9013", "PAID", "EXCEPTION", 190, "TRK-EXC-7733", 145, "Package reported damaged in transit; inspection opened.", [("SH-3004", 2)]),
        ]
        for ord_num, pay_st, ful_st, hrs_ago, trk, ship_hrs_ago, exc_note, items in exception_orders:
            ord_time = now - timedelta(hours=hrs_ago)
            shipped_at = (now - timedelta(hours=ship_hrs_ago)) if ship_hrs_ago is not None else None
            edd = None
            if ful_st in {"IN_TRANSIT", "EXCEPTION"}:
                edd = now - timedelta(days=2)  # past EDD
            elif ful_st == "SHIPPED":
                edd = now + timedelta(days=2)

            order = CustomerOrder(
                order_number=ord_num,
                customer_name=rng.choice(CUSTOMER_NAMES),
                customer_email=f"{ord_num.lower()}@example.com",
                region=rng.choice(REGIONS),
                payment_status=pay_st,
                fulfillment_status=ful_st,
                carrier=rng.choice(CARRIERS) if shipped_at else None,
                tracking_id=trk,
                ordered_at=ord_time,
                shipped_at=shipped_at,
                expected_delivery_date=edd,
                exception_note=exc_note,
                total_amount=0.0,
                is_demo=True,
            )
            db.add(order)
            db.flush()
            tot = 0.0
            for sku, qty in items:
                p = product_map[sku]
                lt = round(qty * p.unit_price, 2)
                tot += lt
                db.add(
                    OrderItem(
                        order_id=order.id,
                        product_id=p.id,
                        quantity=qty,
                        unit_price=p.unit_price,
                        line_total=lt,
                    )
                )
            order.total_amount = round(tot, 2)
            created["customer_orders"] += 1

    # 5. Inventory Movements (auditable ledger)
    existing_movements = db.execute(
        select(func.count(InventoryMovement.id)).where(InventoryMovement.is_demo.is_(True))
    ).scalar_one()
    if existing_movements == 0:
        for sku, p in product_map.items():
            # Opening stock receipt
            open_qty = p.current_stock + rng.randint(15, 60)
            db.add(
                InventoryMovement(
                    product_id=p.id,
                    movement_type="RECEIPT",
                    quantity_delta=open_qty,
                    previous_stock=0,
                    new_stock=open_qty,
                    reference_type="PO",
                    reference_id="OPENING-BAL",
                    reason="Initial warehouse opening balance (demo)",
                    actor="system_seed",
                    is_demo=True,
                    created_at=now - timedelta(days=90),
                )
            )
            # Net sales deduction to align with current_stock
            sale_delta = p.current_stock - open_qty
            if sale_delta != 0:
                db.add(
                    InventoryMovement(
                        product_id=p.id,
                        movement_type="SALE",
                        quantity_delta=sale_delta,
                        previous_stock=open_qty,
                        new_stock=p.current_stock,
                        reference_type="ORDERS_BATCH",
                        reference_id="Q4-SALES",
                        reason="Cumulative fulfilled customer order deductions (demo)",
                        actor="fulfillment_sync",
                        is_demo=True,
                        created_at=now - timedelta(days=rng.randint(1, 14)),
                    )
                )
            created["inventory_movements"] += 2

        # Add a couple of explicit damage/return adjustments for realism
        for sku, mtype, delta, note in [
            ("SH-3001", "DAMAGE", -4, "Outer carton crushed during dock unload."),
            ("AU-2001", "RETURN", -3, "Customer battery defect returns quarantined."),
            ("FW-5001", "ADJUSTMENT", -2, "Cycle count variance reconciled."),
        ]:
            p = product_map[sku]
            db.add(
                InventoryMovement(
                    product_id=p.id,
                    movement_type=mtype,
                    quantity_delta=delta,
                    previous_stock=max(0, p.current_stock - delta),
                    new_stock=p.current_stock,
                    reference_type="QA_CHECK",
                    reference_id=f"ADJ-{sku}",
                    reason=note,
                    actor="warehouse_lead",
                    is_demo=True,
                    created_at=now - timedelta(days=rng.randint(2, 12)),
                )
            )
            created["inventory_movements"] += 1

    # 6. Customer Reviews (190+ reviews covering all 5 complaint topics)
    review_counter = 0
    for sku, row in product_meta.items():
        profile = row[13]
        p = product_map[sku]
        num_reviews = 5 if profile == "healthy" else (3 if profile == "cold_start" else 7)

        for idx in range(num_reviews):
            review_counter += 1
            ext_ref = f"REV-DEMO-{sku}-{idx+1:02d}"
            if db.execute(select(CustomerReview).where(CustomerReview.external_ref == ext_ref)).scalar_one_or_none():
                continue

            days_back = rng.randint(1, min(85, max(5, row[12])))
            rev_date = now - timedelta(days=days_back, hours=rng.randint(0, 23))

            # Assign complaint topic intentionally based on product profile
            topic_choice = None
            if "battery" in profile and idx < 4:
                topic_choice = "battery_issues"
            elif "packaging" in profile and idx < 4:
                topic_choice = "packaging_damage"
            elif "durability" in profile and idx < 4:
                topic_choice = "product_durability"
            elif "sizing" in profile and idx < 4:
                topic_choice = "sizing_fitting"
            elif profile in {"critical_surge", "low_stock"} and idx == 0:
                topic_choice = "delivery_delays"
            elif profile == "healthy" and idx == 0 and rng.random() < 0.25:
                topic_choice = "delivery_delays"

            if topic_choice:
                title, text = rng.choice(COMPLAINT_TEMPLATES[topic_choice])
                rating = rng.choice([1, 2])
            else:
                title, text = rng.choice(POSITIVE_TEMPLATES)
                rating = rng.choice([4, 5, 5])

            analysis = analyze_review_text(f"{title}. {text}", rating=rating)
            db.add(
                CustomerReview(
                    external_ref=ext_ref,
                    product_id=p.id,
                    customer_name=rng.choice(CUSTOMER_NAMES),
                    rating=rating,
                    title=title,
                    review_text=text,
                    sentiment_label=analysis["sentiment_label"],
                    sentiment_score=analysis["sentiment_score"],
                    topics=analysis["topics"],
                    verified_purchase=True,
                    review_date=rev_date,
                    is_demo=True,
                )
            )
            created["reviews"] += 1

    # 7. Initial DRAFT supplier emails (always DRAFT until human approves!)
    existing_drafts = db.execute(
        select(func.count(EmailDraft.id)).where(EmailDraft.is_demo.is_(True))
    ).scalar_one()
    if existing_drafts == 0:
        nvo = supplier_map["SUP-NVO"]
        knt = supplier_map["SUP-KNT"]
        db.add(
            EmailDraft(
                supplier_id=nvo.id,
                purpose="delayed_po",
                recipient_email=nvo.contact_email,
                subject="Urgent Status Request: Overdue Purchase Order PO-2026-1006",
                body=(
                    f"Dear {nvo.contact_name},\n\n"
                    "Purchase order PO-2026-1006 (AU-2001 AeroBuds ANC Wireless Earbuds x60, "
                    "AU-2002 StudioPulse Over-Ear Headphones x30) is past its expected delivery date.\n\n"
                    "Could you please share an updated ship date, carrier tracking reference, and "
                    "confirmation of QA clearance for the battery batch by end of business tomorrow?\n\n"
                    "Best regards,\nOperations Control Tower Team"
                ),
                status="DRAFT",
                related_entity_type="PO",
                related_entity_id="PO-2026-1006",
                generated_by="seed_demo",
                is_demo=True,
            )
        )
        db.add(
            EmailDraft(
                supplier_id=knt.id,
                purpose="quality_complaint",
                recipient_email=knt.contact_email,
                subject="Packaging Damage Quality Review — SH-3001 & SH-3004",
                body=(
                    f"Dear {knt.contact_name},\n\n"
                    "Recent customer feedback indicates recurring packaging damage on shipments of "
                    "SH-3001 (HaloGlow Smart Ambient Lamp) and SH-3004 (LumiStrip RGBIC 5m LED Kit).\n\n"
                    "Please review inner cushioning specifications and confirm protective packaging "
                    "improvements ahead of our next replenishment cycle.\n\n"
                    "Best regards,\nOperations Control Tower Team"
                ),
                status="DRAFT",
                related_entity_type="SUPPLIER",
                related_entity_id=knt.code,
                generated_by="seed_demo",
                is_demo=True,
            )
        )
        created["email_drafts"] = 2

    if any(v > 0 for v in created.values()):
        log_audit_event(
            db,
            actor="system_seed",
            actor_role="admin",
            action="DEMO_DATA_SEEDED",
            entity_type="DATABASE",
            entity_id="demo_v1",
            summary=f"Seeded idempotent demo dataset: {created}",
            details=created,
        )

    return created


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = seed_demo_data()
    logger.info("Demo seed complete: %s", result)
