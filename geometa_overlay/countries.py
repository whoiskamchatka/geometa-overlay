"""Base country table: hard filters that do not depend on metas.

The country list is everything on geometas.com (including countries without metas,
e.g. Kazakhstan). Edit by hand if needed.
"""

COUNTRIES = [
    "Albania", "American Samoa", "Andorra", "Argentina", "Australia", "Austria",
    "Bangladesh", "Belgium", "Bermuda", "Bhutan", "Bolivia", "Botswana", "Brazil",
    "Bulgaria", "Cambodia", "Canada", "Chile", "China", "Christmas Island",
    "Colombia", "Costa Rica", "Croatia", "Curaçao", "Czech Republic", "Denmark",
    "Dominican Republic", "Ecuador", "Estonia", "Eswatini", "Faroe Islands",
    "Finland", "France", "Germany", "Ghana", "Greece", "Greenland", "Guam",
    "Guatemala", "Hong Kong", "Hungary", "Iceland", "India", "Indonesia",
    "Ireland", "Isle of Man", "Israel", "Italy", "Japan", "Jordan", "Kazakhstan",
    "Kenya", "Kyrgyzstan", "Laos", "Latvia", "Lesotho", "Lithuania", "Luxembourg",
    "Madagascar", "Malaysia", "Malta", "Mexico", "Monaco", "Mongolia",
    "Montenegro", "Netherlands", "New Zealand", "Nigeria", "North Macedonia",
    "Northern Mariana Islands", "Norway", "Pakistan", "Palestine", "Panama",
    "Peru", "Philippines", "Poland", "Portugal", "Puerto Rico", "Qatar",
    "Réunion", "Romania", "Russia", "Rwanda", "Senegal", "Serbia", "Singapore",
    "Slovakia", "Slovenia", "South Africa", "South Korea", "Spain", "Sri Lanka",
    "Sweden", "Switzerland", "Taiwan", "Thailand", "Tunisia", "Turkey",
    "U.S. Minor Outlying Islands", "U.S. Virgin Islands", "Uganda", "Ukraine",
    "United Arab Emirates (UAE)", "United Kingdom (UK)",
    "United States of America (USA)", "Uruguay", "Vietnam",
]

# Left-hand traffic. Everything else drives on the right.
LEFT_DRIVING = {
    "Australia", "Bangladesh", "Bermuda", "Bhutan", "Botswana", "Christmas Island",
    "Eswatini", "Hong Kong", "India", "Indonesia", "Ireland", "Isle of Man",
    "Japan", "Kenya", "Lesotho", "Malaysia", "Malta", "New Zealand", "Pakistan",
    "Singapore", "South Africa", "Sri Lanka", "Thailand", "U.S. Virgin Islands",
    "Uganda", "United Kingdom (UK)",
}

# Non-Latin scripts -> countries where they appear on signs / shop fronts.
# Latin does not filter anything (it shows up almost everywhere).
SCRIPTS = {
    "cyrillic": {"Russia", "Ukraine", "Bulgaria", "Serbia", "North Macedonia",
                 "Montenegro", "Kyrgyzstan", "Kazakhstan", "Mongolia"},
    "greek": {"Greece"},
    "hebrew": {"Israel"},
    "arabic": {"Israel", "Jordan", "Palestine", "Qatar", "United Arab Emirates (UAE)",
               "Tunisia", "Pakistan"},
    "thai": {"Thailand"},
    "lao": {"Laos"},
    "khmer": {"Cambodia"},
    "bengali": {"Bangladesh", "India"},
    "devanagari": {"India"},
    "other_indic": {"India"},  # Kannada, Telugu, Malayalam, Gurmukhi...
    "tamil": {"India", "Sri Lanka", "Singapore", "Malaysia"},
    "sinhala": {"Sri Lanka"},
    "tibetan_dzongkha": {"Bhutan"},
    "chinese": {"China", "Hong Kong", "Taiwan", "Singapore", "Malaysia"},
    "japanese_kana": {"Japan"},
    "korean_hangul": {"South Korea"},
}

# Hemispheres, for the sun meta (with a compass: the sun in the north -> southern hemisphere).
# Countries on or near the equator are in neither set and are never filtered.
SOUTHERN = {
    "American Samoa", "Argentina", "Australia", "Bolivia", "Botswana", "Brazil", "Chile",
    "Christmas Island", "Eswatini", "Lesotho", "Madagascar", "New Zealand", "Peru", "Réunion",
    "South Africa", "Uruguay",
}
EQUATORIAL = {"Colombia", "Ecuador", "Indonesia", "Kenya", "Malaysia", "Rwanda", "Singapore", "Uganda"}
NORTHERN = set(COUNTRIES) - SOUTHERN - EQUATORIAL

assert LEFT_DRIVING <= set(COUNTRIES)
assert SOUTHERN <= set(COUNTRIES) and EQUATORIAL <= set(COUNTRIES)
assert all(s <= set(COUNTRIES) for s in SCRIPTS.values())
