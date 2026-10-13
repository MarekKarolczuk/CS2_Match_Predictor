"""
Definicje seedów podzielone na koszyki ELO / Skill Level.
Uzupełniaj listy nickami graczy z platformy FACEIT.
"""

# Koszyk 1: Level 1–3 (Początkujący)
SEEDS_LVL_1_3: list[str] = [
    "dezypeek", "baltika_061", "_roller_", "bUkCHeee", "maxxsimlol", "v1R91", "dvnugl",
    "windyseal", "Belj0", "eRebos__", "xaxakola", "MasterCoin1","BOZINESS", "BABA_YAGA__2", "jamaa7", 
    "KrY---", "s3pr0", "Moo6790", "__20ver", "dombii_","Mahdi11","Almat0203", "g-freshz"
]

# Koszyk 2: Level 4–7 (Low elo)
SEEDS_LVL_4_7: list[str] = [
    "pMaria17","skardalf", "takovvv", "segma69", "drsala7", "XN10",
    "meteope", "Malki-RS7", "--Juska--", "Kooveejii", "-santos-_", 
    "stoufa92", "hades_00_", "ibrxmv", "akd-", "JustSaying", "Zirgorr",
    "ToyChica", "godstar-_-","AN4LLINGUS", "-L3ka", "Anyupro", "p1pnik",

]

# Koszyk 3: Level 8–9 (Mid_elo)
SEEDS_LVL_8_9: list[str] = [
    # "nick3",
    "jetsukao", "Devian", "Marazo", "PalmR0", "_nexcs", "skyqu1k", "0negin",
    "kkogaj","sku1yak", "Ve1ngeer", "PACANVADIDAS", "snookieee", "whif", "dof1",
]

# Koszyk 4: Level 10 (2000-2200)
SEEDS_ELO_2000_2250: list[str] = [
    "frp-", "omg360mlg", "MusorDr0py", "-M1k4", "Chojr4k",
]

# Koszyk 5: Level 10 Mid (2250–2600 ELO)
SEEDS_ELO_2250_2600: list[str] = [
   "Rocceroo", "paszaBiceps", "ScvmP1", "-H1TM4N", "nmarek", "_TrEmP_", "GHOSTLYSTRje", "PAGO" 
]

# Koszyk 6: Level 10 High (2600–3000 ELO)
SEEDS_ELO_2600_3000: list[str] = [
    "D0KT0R3N","le0-", "drekiN", "STORM2h", "Totty_", 
]

# Koszyk 7: Level 10 Elite (3000–3500 ELO)
SEEDS_ELO_3000_3500: list[str] = [
    "blameF", "Donzzy", "lulii-", "Murlok-", 
]

# Koszyk 8: 3500+ / Pro (Challenger, FPL, zawodowcy)
SEEDS_ELO_3500_PLUS: list[str] = [
    "kRaSnaL", "donk666", "cronuss", "xseveN", 
]

# Złączona płaska lista wszystkich seedów
ALL_SEEDS: list[str] = (
    SEEDS_LVL_1_3
    + SEEDS_LVL_4_7
    + SEEDS_LVL_8_9
    + SEEDS_ELO_2000_2250
    + SEEDS_ELO_2250_2600
    + SEEDS_ELO_2600_3000
    + SEEDS_ELO_3000_3500
    + SEEDS_ELO_3500_PLUS
)