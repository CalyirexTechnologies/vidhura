"""Starter catalogues per industry template. Owners edit everything; GST rates are suggestions to confirm with a CA.

Each item: (name, price ₹, cost ₹, tax %, hsn/sac, kind, duration min, variants [(name, price ₹, cost ₹)])
"""

P, S = "product", "service"

CAFE = [
    ("Coffee & tea", "#7c4a1e", True, [
        ("Filter coffee", 40, 12, 5, "996331", P, None, []),
        ("Cappuccino", 140, 38, 5, "996331", P, None, [("Regular", 140, 38), ("Large", 170, 48)]),
        ("Cold coffee", 160, 45, 5, "996331", P, None, []),
        ("Masala chai", 35, 9, 5, "996331", P, None, []),
    ]),
    ("Food", "#b45309", True, [
        ("Masala dosa", 110, 32, 5, "996331", P, None, []),
        ("Idli vada", 80, 22, 5, "996331", P, None, []),
        ("Paneer sandwich", 150, 55, 5, "996331", P, None, []),
        ("Veg puff", 45, 14, 5, "996331", P, None, []),
    ]),
    ("Desserts", "#be185d", True, [
        ("Chocolate brownie", 120, 38, 5, "996331", P, None, []),
        ("Gulab jamun", 60, 15, 5, "996331", P, None, []),
    ]),
]

SALON = [
    ("Hair", "#7c3aed", True, [
        ("Haircut (women)", 600, 40, 5, "999721", S, 45, []),
        ("Haircut (men)", 300, 20, 5, "999721", S, 30, []),
        ("Hair colour", 2500, 650, 5, "999721", S, 120, [("Root touch-up", 1500, 380), ("Global", 2500, 650)]),
        ("Hair spa", 1200, 250, 5, "999721", S, 60, []),
        ("Blow-dry", 500, 30, 5, "999721", S, 30, []),
    ]),
    ("Skin", "#db2777", True, [
        ("Clean-up", 800, 150, 5, "999722", S, 45, []),
        ("Facial", 1800, 420, 5, "999722", S, 75, []),
    ]),
    ("Nails", "#e11d48", True, [
        ("Manicure", 600, 90, 5, "999722", S, 40, []),
        ("Pedicure", 800, 120, 5, "999722", S, 50, []),
        ("Gel polish", 900, 200, 5, "999722", S, 45, []),
    ]),
    ("Retail", "#0f766e", True, [
        ("Shampoo 250 ml", 650, 390, 18, "3305", P, None, []),
        ("Hair serum", 750, 450, 18, "3305", P, None, []),
    ]),
]

# Kirana / general store: printed MRPs include GST; margins are thin, as in a real kirana.
RETAIL = [
    ("Staples", "#b45309", True, [
        ("Sona masoori rice 5 kg", 350, 300, 5, "1006", P, None, []),
        ("Basmati rice 1 kg", 140, 112, 5, "1006", P, None, []),
        ("Wheat atta 5 kg", 290, 245, 5, "1101", P, None, []),
        ("Toor dal 1 kg", 160, 138, 5, "0713", P, None, []),
        ("Sugar 1 kg", 48, 42, 5, "1701", P, None, []),
        ("Sunflower oil 1 L", 160, 138, 5, "1512", P, None, []),
        ("Iodised salt 1 kg", 28, 22, 0, "2501", P, None, []),
    ]),
    ("Packaged food", "#c2410c", True, [
        ("Tea powder 250 g", 140, 115, 5, "0902", P, None, []),
        ("Filter coffee powder 200 g", 120, 98, 5, "0901", P, None, []),
        ("Glucose biscuits 250 g", 30, 25, 5, "1905", P, None, []),
        ("Instant noodles, pack of 4", 56, 47, 5, "1902", P, None, []),
        ("Namkeen mixture 200 g", 55, 44, 5, "2106", P, None, []),
    ]),
    ("Dairy, bread & eggs", "#a16207", True, [
        ("Toned milk 500 ml", 28, 25, 0, "0401", P, None, []),
        ("Curd 400 g", 35, 30, 5, "0403", P, None, []),
        ("Paneer 200 g", 90, 75, 0, "0406", P, None, []),
        ("White bread", 40, 34, 0, "1905", P, None, []),
        ("Eggs, pack of 6", 48, 40, 0, "0407", P, None, []),
    ]),
    ("Household", "#475569", True, [
        ("Detergent powder 1 kg", 120, 98, 18, "3402", P, None, []),
        ("Dishwash bar", 20, 16, 18, "3402", P, None, []),
        ("Agarbatti", 30, 22, 5, "3307", P, None, []),
    ]),
    ("Personal care", "#0369a1", True, [
        ("Bath soap", 45, 36, 5, "3401", P, None, []),
        ("Toothpaste 150 g", 110, 88, 5, "3306", P, None, []),
        ("Coconut oil 200 ml", 95, 78, 5, "1513", P, None, []),
    ]),
]

# Bakery & sweets: the counter, the day's bakes, and boxes for festival orders.
BAKERY = [
    ("Breads & buns", "#a16207", True, [
        ("Milk bread 400 g", 45, 22, 0, "1905", P, None, []),
        ("Brown bread", 55, 28, 0, "1905", P, None, []),
        ("Pav, pack of 6", 30, 14, 0, "1905", P, None, []),
        ("Sweet bun", 15, 6, 5, "1905", P, None, []),
        ("Rusk 300 g", 70, 38, 5, "1905", P, None, []),
    ]),
    ("Cakes & pastries", "#be185d", True, [
        ("Black forest pastry", 80, 30, 5, "1905", P, None, []),
        ("Pineapple pastry", 70, 26, 5, "1905", P, None, []),
        ("Cup cake", 40, 16, 5, "1905", P, None, []),
        ("Plum cake", 280, 120, 5, "1905", P, None, [("500 g", 280, 120), ("1 kg", 520, 230)]),
        ("Black forest cake", 650, 280, 5, "1905", P, None, [("Half kg", 360, 150), ("1 kg", 650, 280)]),
    ]),
    ("Snacks", "#b45309", True, [
        ("Veg puff", 25, 9, 5, "1905", P, None, []),
        ("Egg puff", 30, 12, 5, "1905", P, None, []),
        ("Paneer roll", 60, 25, 5, "1905", P, None, []),
        ("Samosa", 20, 8, 5, "2106", P, None, []),
    ]),
    ("Biscuits & cookies", "#92400e", True, [
        ("Butter biscuits 250 g", 90, 42, 5, "1905", P, None, []),
        ("Coconut cookies 250 g", 80, 38, 5, "1905", P, None, []),
        ("Khari 200 g", 60, 28, 5, "1905", P, None, []),
    ]),
    ("Sweets", "#c2410c", True, [
        ("Kaju katli", 300, 190, 5, "2106", P, None, [("250 g", 300, 190), ("500 g", 580, 370)]),
        ("Mysore pak 250 g", 160, 80, 5, "2106", P, None, []),
        ("Motichoor laddu 500 g", 240, 120, 5, "2106", P, None, []),
        ("Gulab jamun, 2 pieces", 40, 15, 5, "2106", P, None, []),
        ("Festival sweet box 1 kg", 650, 360, 5, "2106", P, None, []),
    ]),
    ("Drinks", "#7c4a1e", True, [
        ("Tea", 15, 5, 5, "996331", P, None, []),
    ]),
]

# Clothing / boutique: each size and colour is its own item, so stock and reorders stay exact. Clothes and shoes
# under ₹2,500 a piece are 5% GST; alterations are tailoring services.
BOUTIQUE = [
    ("Women", "#be185d", True, [
        ("Cotton kurti, blue (M)", 799, 420, 5, "6204", P, None, []),
        ("Cotton kurti, blue (L)", 799, 420, 5, "6204", P, None, []),
        ("Cotton kurti, blue (XL)", 849, 450, 5, "6204", P, None, []),
        ("Rayon kurti, maroon (M)", 699, 360, 5, "6204", P, None, []),
        ("Kurti set with dupatta (L)", 1499, 820, 5, "6204", P, None, []),
        ("Cotton saree", 1299, 750, 5, "5208", P, None, []),
        ("Leggings, free size", 349, 160, 5, "6104", P, None, []),
    ]),
    ("Men", "#1e40af", True, [
        ("Formal shirt, white (40)", 999, 520, 5, "6205", P, None, []),
        ("Formal shirt, white (42)", 999, 520, 5, "6205", P, None, []),
        ("Jeans, dark blue (32)", 1499, 800, 5, "6203", P, None, []),
        ("Jeans, dark blue (34)", 1499, 800, 5, "6203", P, None, []),
        ("Round-neck T-shirt, black (M)", 399, 190, 5, "6109", P, None, []),
        ("Round-neck T-shirt, black (L)", 399, 190, 5, "6109", P, None, []),
    ]),
    ("Kids", "#7c3aed", True, [
        ("Girls' frock (4-5 yrs)", 649, 330, 5, "6204", P, None, []),
        ("Boys' T-shirt and shorts set (6-7 yrs)", 549, 280, 5, "6103", P, None, []),
    ]),
    ("Footwear & accessories", "#92400e", True, [
        ("Women's sandals (size 6)", 899, 480, 5, "6402", P, None, []),
        ("Imitation earrings", 299, 110, 3, "7117", P, None, []),
    ]),
    ("Alterations", "#475569", True, [
        ("Pant length alteration", 100, 20, 5, "998821", S, 20, []),
        ("Kurti fitting", 200, 40, 5, "998821", S, 30, []),
        ("Saree fall and pico", 150, 40, 5, "998821", S, 45, []),
        ("Blouse stitching", 650, 180, 5, "998821", S, 120, []),
    ]),
]

# Gym / fitness studio: plans, training and passes are sold as items (no expiry tracking yet). Cost is the share of
# trainer time, power and upkeep, so the margin report means something.
GYM = [
    ("Plans", "#c2410c", True, [
        ("Monthly plan", 1500, 350, 5, "999723", S, None, []),
        ("Quarterly plan", 4000, 950, 5, "999723", S, None, []),
        ("Half-yearly plan", 7000, 1800, 5, "999723", S, None, []),
        ("Yearly plan", 12000, 3300, 5, "999723", S, None, []),
        ("Couple monthly plan", 2700, 700, 5, "999723", S, None, []),
        ("Student monthly plan", 1200, 320, 5, "999723", S, None, []),
        ("Day pass", 200, 40, 5, "999723", S, None, []),
        ("Joining fee", 500, 60, 5, "999723", S, None, []),
    ]),
    ("Training & classes", "#9a3412", True, [
        ("Personal training, 1 session", 600, 250, 5, "999723", S, 60, []),
        ("Personal training, 12 sessions", 6000, 2500, 5, "999723", S, None, []),
        ("Yoga, monthly", 1200, 400, 5, "999723", S, None, []),
        ("Zumba, monthly", 1200, 400, 5, "999723", S, None, []),
        ("Diet consultation", 800, 150, 5, "999723", S, 30, []),
        ("Body fat check", 300, 50, 5, "999723", S, 15, []),
        ("Locker, monthly", 300, 40, 5, "999723", S, None, []),
    ]),
    ("Shop", "#475569", True, [
        ("Whey protein 1 kg", 2800, 2000, 18, "2106", P, None, []),
        ("Packaged water 1 L", 20, 9, 5, "2201", P, None, []),
        ("Shaker bottle", 250, 100, 18, "3924", P, None, []),
        ("Gym gloves", 450, 200, 5, "6116", P, None, []),
    ]),
]

SERVICES = [
    ("Service visits", "#334155", False, [
        ("AC service", 600, 150, 18, "998719", S, 60, []),
        ("Repair visit", 350, 50, 18, "998719", S, 45, []),
    ]),
    ("Contracts", "#475569", False, [
        ("Annual maintenance contract", 4500, 1200, 18, "998719", S, None, []),
    ]),
]

CATALOGUES = {"cafe": CAFE, "salon": SALON, "retail": RETAIL, "bakery": BAKERY, "boutique": BOUTIQUE, "gym": GYM,
              "services": SERVICES}


def install(template_key: str) -> int:
    """Create the template's categories and items inside the active tenant. Returns the number of items."""
    from .models import Category, Item, ItemVariant

    count = 0
    for c_pos, (cat_name, color, inclusive, items) in enumerate(CATALOGUES.get(template_key, [])):
        category = Category.objects.create(name=cat_name, color=color, tax_inclusive=inclusive, position=c_pos)
        for i_pos, (name, price, cost, tax, hsn, kind, minutes, variants) in enumerate(items):
            item = Item.objects.create(category=category, kind=kind, name=name, price_paise=price * 100,
                                       cost_paise=cost * 100, tax_bp=tax * 100, hsn_code=hsn, duration_min=minutes,
                                       position=i_pos)
            for v_pos, (v_name, v_price, v_cost) in enumerate(variants):
                ItemVariant.objects.create(item=item, name=v_name, price_paise=v_price * 100,
                                           cost_paise=v_cost * 100, position=v_pos)
            count += 1
    return count
