"""Reference data loaded at seed time.

US state centroids are approximate geographic centres (public-domain geography), used only to
place records whose source gives no finer location. Such records are flagged
``COORDINATE_STATE_CENTROID``.
"""

PATHOGENS = [
    ("sars-cov-2", "SARS-CoV-2", "virus", [("realm", "Riboviria"), ("family", "Coronaviridae"), ("genus", "Betacoronavirus")]),
    ("influenza-a", "Influenza A virus", "virus", [("family", "Orthomyxoviridae"), ("genus", "Alphainfluenzavirus")]),
    ("influenza-a-h5n1", "Influenza A(H5N1)", "virus", [("family", "Orthomyxoviridae"), ("genus", "Alphainfluenzavirus"), ("subtype", "H5N1")]),
    ("rsv", "Respiratory syncytial virus", "virus", [("family", "Pneumoviridae"), ("genus", "Orthopneumovirus")]),
    ("norovirus", "Norovirus", "virus", [("family", "Caliciviridae"), ("genus", "Norovirus")]),
    ("mpox", "Mpox virus", "virus", [("family", "Poxviridae"), ("genus", "Orthopoxvirus")]),
    ("salmonella-enterica", "Salmonella enterica", "bacterium", [("family", "Enterobacteriaceae"), ("genus", "Salmonella")]),
    ("escherichia-coli", "Escherichia coli", "bacterium", [("family", "Enterobacteriaceae"), ("genus", "Escherichia")]),
    ("klebsiella-pneumoniae", "Klebsiella pneumoniae", "bacterium", [("family", "Enterobacteriaceae"), ("genus", "Klebsiella")]),
    ("vibrio-cholerae", "Vibrio cholerae", "bacterium", [("family", "Vibrionaceae"), ("genus", "Vibrio")]),
    ("leptospira", "Leptospira spp.", "bacterium", [("family", "Leptospiraceae"), ("genus", "Leptospira")]),
]

SPECIES = [
    ("poultry", "Poultry (domestic birds)", "Gallus gallus domesticus", "poultry"),
    ("cattle", "Cattle", "Bos taurus", "domestic"),
    ("swine", "Swine", "Sus scrofa domesticus", "domestic"),
    ("wild-birds", "Wild birds", None, "wild"),
    ("dogs", "Dogs", "Canis lupus familiaris", "domestic"),
    ("rodents", "Rodents", None, "wild"),
]

# (abbr, name, fips, lat, lon)
US_STATES = [
    ("AL", "Alabama", "01", 32.806, -86.791), ("AK", "Alaska", "02", 61.370, -152.404), ("AZ", "Arizona", "04", 33.729, -111.431),
    ("AR", "Arkansas", "05", 34.970, -92.373), ("CA", "California", "06", 36.116, -119.682), ("CO", "Colorado", "08", 39.060, -105.311),
    ("CT", "Connecticut", "09", 41.598, -72.755), ("DE", "Delaware", "10", 39.319, -75.507), ("DC", "District of Columbia", "11", 38.897, -77.026),
    ("FL", "Florida", "12", 27.766, -81.687), ("GA", "Georgia", "13", 33.040, -83.643), ("HI", "Hawaii", "15", 21.094, -157.498),
    ("ID", "Idaho", "16", 44.240, -114.479), ("IL", "Illinois", "17", 40.349, -88.986), ("IN", "Indiana", "18", 39.849, -86.258),
    ("IA", "Iowa", "19", 42.012, -93.211), ("KS", "Kansas", "20", 38.527, -96.726), ("KY", "Kentucky", "21", 37.668, -84.670),
    ("LA", "Louisiana", "22", 31.169, -91.868), ("ME", "Maine", "23", 44.693, -69.382), ("MD", "Maryland", "24", 39.064, -76.802),
    ("MA", "Massachusetts", "25", 42.230, -71.530), ("MI", "Michigan", "26", 43.327, -84.536), ("MN", "Minnesota", "27", 45.694, -93.900),
    ("MS", "Mississippi", "28", 32.742, -89.679), ("MO", "Missouri", "29", 38.456, -92.288), ("MT", "Montana", "30", 46.922, -110.454),
    ("NE", "Nebraska", "31", 41.125, -98.268), ("NV", "Nevada", "32", 38.314, -117.055), ("NH", "New Hampshire", "33", 43.452, -71.564),
    ("NJ", "New Jersey", "34", 40.299, -74.521), ("NM", "New Mexico", "35", 34.841, -106.249), ("NY", "New York", "36", 42.166, -74.948),
    ("NC", "North Carolina", "37", 35.630, -79.806), ("ND", "North Dakota", "38", 47.529, -99.784), ("OH", "Ohio", "39", 40.388, -82.765),
    ("OK", "Oklahoma", "40", 35.565, -96.929), ("OR", "Oregon", "41", 44.572, -122.071), ("PA", "Pennsylvania", "42", 40.591, -77.210),
    ("RI", "Rhode Island", "44", 41.681, -71.512), ("SC", "South Carolina", "45", 33.857, -80.945), ("SD", "South Dakota", "46", 44.300, -99.439),
    ("TN", "Tennessee", "47", 35.748, -86.692), ("TX", "Texas", "48", 31.054, -97.563), ("UT", "Utah", "49", 40.150, -111.862),
    ("VT", "Vermont", "50", 44.046, -72.711), ("VA", "Virginia", "51", 37.769, -78.170), ("WA", "Washington", "53", 47.401, -121.490),
    ("WV", "West Virginia", "54", 38.491, -80.954), ("WI", "Wisconsin", "55", 44.269, -89.616), ("WY", "Wyoming", "56", 42.756, -107.302),
    ("PR", "Puerto Rico", "72", 18.221, -66.590),
]
STATE_BY_ABBR = {s[0]: s for s in US_STATES}
STATE_BY_FIPS = {s[2]: s for s in US_STATES}
STATE_BY_NAME = {s[1].lower(): s for s in US_STATES}

# Fictional geography used only by the synthetic generator. Every area is flagged is_synthetic.
SYNTHETIC_REGION = ("SYN", "Synthetic Demonstration Region (simulated)", 21.15, 79.09)
SYNTHETIC_DISTRICTS = [
    ("SYN-D01", "District Arden (simulated)", 21.30, 78.85, 410_000),
    ("SYN-D02", "District Belmar (simulated)", 21.32, 79.20, 655_000),
    ("SYN-D03", "District Corvin (simulated)", 21.05, 78.95, 298_000),
    ("SYN-D04", "District Dunmere (simulated)", 21.02, 79.30, 520_000),
    ("SYN-D05", "District Elsford (simulated)", 20.85, 79.10, 233_000),
    ("SYN-D06", "District Fenwick (simulated)", 21.48, 79.05, 187_000),
]
