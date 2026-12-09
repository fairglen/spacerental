"""What the venue says about itself and its rooms (U04).

One place for the facts both writers of a venue use: `app.bootstrap` (a real
deployment) and `app.seed` (demo data). They are the marketing site's too —
`flowspace-site/assets/data/business.json` — and `tests/test_bootstrap.py`
pins these constants to that file.

The rooms are equipped alike, so they share one tag set and one capacity.
Nothing here claims air conditioning or soundproofing: the venue has neither.
"""

# Two paragraphs; the line break is part of the text and the pages keep it.
VENUE_DESCRIPTION = (
    "Salas equipadas para profissionais de saúde e bem-estar. "
    "Reserve à hora e trabalhe à sua maneira.\n"
    "Um espaço partilhado onde cada profissional mantém a sua autonomia "
    "e a sua forma de trabalhar."
)
VENUE_DESCRIPTION_EN = (
    "Fully equipped rooms for health and wellness professionals. "
    "Book by the hour and work your own way.\n"
    "A shared space where each professional keeps their autonomy "
    "and their own way of working."
)
# Tags are stored in Portuguese; the app translates the ones it knows
# (frontend/lib/spaceText.ts).
ROOM_AMENITIES = ("Poltronas confortáveis", "Secretária", "Wi-Fi")
ROOM_CAPACITY = 4
VENUE_AMENITIES = ("Wi-Fi",)
