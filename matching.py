"""What the user looks for ("wishes") and how well an offer fits it,
worked out by the program alone, before any model reads an offer:

    terms()     what to search the portals for: the user's keywords and
                roles, or, while they've written none, what the analysis
                suggested
    judge()     what of the user's wishes an offer doesn't meet: a
                contract not sought or a word to avoid rule it out; the
                wrong place (farther than the user's distance from their
                cities; costing less the less one goes to the office),
                way of working or level, too little pay (or none given,
                if the user wants it given) cost points, taken off its
                scores, the program's and the model's (unless the user
                wants every wish to rule out)
    prescore()  0..1, how promising an offer looks: its title against the
                roles sought, its skills against the candidate's

Offers that pass go to the model (agents.review_offer) best first, as many
a day as the user allows; it judges how they fit the candidate, the points
for unmet wishes are taken off by the program.
"""

import re

import candidate
import portals

MODES = [("remote", "zdalnie"), ("hybrid", "hybrydowo"),
         ("office", "stacjonarnie")]
CONTRACTS = [("uop", "umowa o pracę"), ("b2b", "B2B"),
             ("other", "inna (zlecenie, dzieło, staż)")]
LEVELS = [("intern", "staż / praktyki"), ("junior", "junior"),
          ("mid", "mid"), ("senior", "senior"),
          ("lead", "lead / ekspert / kierownik")]
LISTS = ("roles", "keywords", "cities", "avoid")
CHOICES = {"modes": MODES, "contracts": CONTRACTS, "levels": LEVELS}
MAX_ENTRIES = 20  # in a list of the form
MAX_ENTRY = 80
# Rough złoty rates, for pay in other currencies against the user's least.
RATES = {"PLN": 1, "EUR": 4.3, "USD": 4.0, "GBP": 5.0, "CHF": 4.5}
# Kilometres from the user's cities within which offers do, unless they
# set their own; and the most they may.
DISTANCE = 30
MAX_DISTANCE = 300
# Points (of a score 0..100) an offer loses for each wish it doesn't meet:
# a level next to the ones sought, one farther, not saying what it pays
# when the user wants it said, and pay below the least, a point a percent
# short, at most salary_max.
PENALTY = {"level": 10, "levels": 25, "no_salary": 10, "salary_max": 40}
# A way of working the user didn't choose, by the offer's...
MODE_PENALTY = {"remote": 5, "hybrid": 15, "office": 25}
# ...and a place farther than their distance from their cities, by the
# offer's way of working ("": not known): working from home, where the
# office is matters little; going there every day, a lot.
PLACE_PENALTY = {"remote": 5, "hybrid": 20, "office": 40, "": 20}
# Rated offers scoring less than this (with what unmet wishes cost) are
# shown only on request.
WEAK_SCORE = 50
# Offers scoring less than this aren't kept for the user at all.
MIN_PRESCORE = 0.15


def empty():
    return {"roles": [], "keywords": [], "cities": [], "avoid": [],
            "modes": [], "contracts": [], "levels": [], "portals": [],
            "salary_min": None, "no_salary": True,
            "distance": DISTANCE, "flexible": True}


def clean(raw):
    """The wishes from the form, fitted to their shape."""
    raw = raw if isinstance(raw, dict) else {}
    wishes = empty()
    for key in LISTS:
        wishes[key] = candidate.clean_value("list", raw.get(key),
                                            MAX_ENTRY)[:MAX_ENTRIES]
    for key, options in CHOICES.items():
        allowed = [k for k, _ in options]
        wishes[key] = [k for k in allowed if k in (raw.get(key) or [])]
    wishes["portals"] = [p for p in portals.PORTALS
                         if p in (raw.get("portals") or [])]
    try:
        salary = int(float(str(raw.get("salary_min") or "").replace(
            " ", "").replace(",", ".")))
        wishes["salary_min"] = salary if 0 < salary < 10 ** 6 else None
    except ValueError:
        wishes["salary_min"] = None
    # offers that don't say what they pay are shown unless turned off
    wishes["no_salary"] = raw.get("no_salary") is not False
    wishes["flexible"] = raw.get("flexible") is not False
    try:
        distance = int(float(str(raw.get("distance")).replace(",", ".")))
        wishes["distance"] = max(0, min(MAX_DISTANCE, distance))
    except ValueError:
        wishes["distance"] = DISTANCE
    return wishes


def schema():
    """The choices for the page's form."""
    return {"modes": MODES, "contracts": CONTRACTS, "levels": LEVELS,
            "portals": [{"id": k, "name": v.get("name") or k,
                         "country": v.get("country") or "",
                         "site": v.get("site") or "",
                         "default": v.get("default", True)}
                        for k, v in portals.PORTALS.items()],
            "max": MAX_ENTRIES}


def describe(wishes, text="", criteria=True):
    """The wishes as text for a model; without the `criteria` the program
    judges by itself (place, way of working, pay, contract, level)."""
    names = {k: dict(v) for k, v in CHOICES.items()}
    lines = []
    for key, label in (("roles", "Stanowiska / czym chce się zajmować"),
                       ("keywords", "Słowa kluczowe"),
                       ("cities", "Miejscowości (z okolicą)"),
                       ("avoid", "Unika")):
        if wishes.get(key) and (criteria or key in ("roles", "keywords")):
            lines.append("%s: %s" % (label, ", ".join(wishes[key])))
    for key, label in (("modes", "Tryb pracy"), ("contracts", "Umowa"),
                       ("levels", "Poziom")) if criteria else ():
        if wishes.get(key):
            lines.append("%s: %s" % (label, ", ".join(
                names[key][k] for k in wishes[key])))
    if not criteria:
        return "\n".join(lines + ([text] if text else []))
    if wishes.get("cities") and wishes.get("distance"):
        lines.append("Odległość od tych miejscowości: do %d km"
                     % wishes["distance"])
    if wishes.get("salary_min"):
        lines.append("Wynagrodzenie co najmniej: %d PLN miesięcznie"
                     % wishes["salary_min"])
    if wishes.get("no_salary") is False:
        lines.append("Tylko oferty z podanym wynagrodzeniem")
    if text:
        lines.append(text)
    return "\n".join(lines)


def terms(wishes, analysis):
    """What to search the portals for: the user's keywords and roles, by
    turns (the first of each first), each once; with neither, the roles
    and keywords of the analysis' best career paths."""
    keywords, roles = wishes.get("keywords") or [], wishes.get("roles") or []
    found = [term for pair in zip(keywords, roles) for term in pair] + \
        keywords[len(roles):] + roles[len(keywords):]
    if not found and analysis:
        paths = sorted(analysis.get("career_paths") or [],
                       key=lambda p: {"wysokie": 0, "średnie": 1}.get(
                           p.get("fit"), 2))
        for path in paths[:2]:
            found += (path.get("roles") or [])[:2]
            found += (path.get("keywords") or [])[:2]
    out, seen = [], set()
    for term in found:
        term = re.sub(r"\s+", " ", term).strip()
        key = candidate.normalize(term)
        if term and key and key not in seen:
            seen.add(key)
            out.append(term)
    return out


# --- judging an offer by what's known of it ------------------------------

CITY_NAMES = {"warsaw": "warszawa", "cracow": "krakow", "krakau": "krakow",
              "breslau": "wroclaw", "danzig": "gdansk", "posen": "poznan"}


def _city(city):
    """A city's name to compare: "Warsaw" and "Warszawa" are the same."""
    name = candidate.normalize(city)
    return CITY_NAMES.get(name, name)


LEVEL_ORDER = [k for k, _ in LEVELS]


def reasons(offer, wishes, near=None):
    """What of the user's wishes the offer doesn't meet: [(a short reason
    in Polish, the points it costs, or None when it rules the offer out
    whatever else)]. `near`: whether any of the offer's places is near
    enough to the user's cities (None: not known, the cities' names are
    compared). A contract not sought and words to avoid rule an offer
    out; the rest costs points (PENALTY, MODE_PENALTY, PLACE_PENALTY)."""
    found = []
    contracts = wishes.get("contracts") or []
    if contracts and offer["contracts"] and \
            not set(offer["contracts"]) & set(contracts):
        names = dict(CONTRACTS)
        found.append(("umowa: " + ", ".join(
            names.get(c, c) for c in offer["contracts"]), None))
    modes = wishes.get("modes") or []
    if modes and offer["mode"] and offer["mode"] not in modes:
        found.append(("tryb: " + dict(MODES)[offer["mode"]],
                      MODE_PENALTY[offer["mode"]]))
    cities = {_city(c) for c in wishes.get("cities") or []}
    if cities and offer["cities"]:
        if near is None:
            near = any(_city(c) in cities for c in offer["cities"])
        if not near:
            found.append(("miejsce: " + ", ".join(offer["cities"][:2]) + (
                "…" if len(offer["cities"]) > 2 else ""),
                PLACE_PENALTY[offer["mode"]]))
    seen = candidate.normalize(offer["title"] + " " + offer["company"])
    for word in wishes.get("avoid") or []:
        word = candidate.normalize(word)
        if word and re.search(r"\b%s\b" % re.escape(word), seen):
            found.append(("unikane słowo", None))
            break
    if wishes.get("no_salary") is False and not offer.get("salary_max"):
        found.append(("brak widełek", PENALTY["no_salary"]))
    least = wishes.get("salary_min")
    if least and offer.get("salary_max") and \
            offer.get("currency") in RATES:
        pay = offer["salary_max"] * RATES[offer["currency"]]
        if pay < least:
            short = (least - pay) / least
            found.append(("wynagrodzenie do %s PLN" % format(
                round(pay, -2), ",.0f").replace(",", " "), min(
                    PENALTY["salary_max"], round(short * 100))))
    levels = wishes.get("levels") or []
    if levels and offer["level"] in LEVEL_ORDER and offer["level"] not in levels:
        steps = min(abs(LEVEL_ORDER.index(offer["level"]) -
                        LEVEL_ORDER.index(l)) for l in levels)
        found.append(("poziom: " + dict(LEVELS)[offer["level"]],
                      PENALTY["level"] if steps == 1 else PENALTY["levels"]))
    return found


def judge(offer, wishes, near=None):
    """(ruled out, the points unmet wishes cost, [(reason, points)]): an
    offer is ruled out by a wish that rules out (contract, words to
    avoid), or by any unmet one if the user turned weighing off
    (`flexible`)."""
    found = reasons(offer, wishes, near)
    flexible = wishes.get("flexible") is not False
    out = any(points is None or not flexible for _, points in found)
    unmet = [(reason, points) for reason, points in found
             if points is not None]
    return out, sum(points for _, points in unmet), unmet


def rule_out(offer, wishes, near=None):
    """Why the offer is ruled out (the first reason), or None."""
    found = reasons(offer, wishes, near)
    flexible = wishes.get("flexible") is not False
    return next((reason for reason, points in found
                 if points is None or not flexible), None)


def skill_names(profile, wishes):
    """The candidate's skills and keywords, normalized, and their
    languages, as "lang:<name>" (see has_skill())."""
    names = {"lang:" + language for language in (
        candidate.language_of(i["name"])
        for i in profile["sections"]["languages"]) if language}
    for item in profile["sections"]["skills"]:
        names.add(candidate.normalize(item["name"]))
    for item in profile["sections"]["experience"] + \
            profile["sections"]["projects"]:
        names.update(candidate.normalize(s) for s in item.get("skills") or [])
    names.update(candidate.normalize(k) for k in wishes.get("keywords") or [])
    names.discard("")
    return names


def _role_match(title, role):
    """0..1: how much of a role sought the offer's title names (its words,
    whatever the inflection), or how alike they are."""
    words = candidate.stems(role)
    share = len(words & candidate.stems(title)) / len(words) if words else 0
    return max(share, candidate.similarity(title, role) or 0.0)


def has_skill(name, skills):
    """Whether the candidate has a skill an offer asks for, by
    skill_names(): by its name, or the language it names ("język
    angielski (B2)" for one who speaks English)."""
    if candidate.normalize(name) in skills:
        return True
    language = candidate.language_of(name)
    return bool(language) and "lang:" + language in skills


def prescore(offer, wishes, skills, analysis=None):
    """0..1: how promising the offer looks. The title against the roles
    sought (or, without any, the analysis' roles) counts most, then how
    many of the offer's skills the candidate has, then keywords in the
    title."""
    roles = list(wishes.get("roles") or [])
    if not roles and analysis:
        for path in analysis.get("career_paths") or []:
            roles += [path.get("title") or ""] + (path.get("roles") or [])
    title = offer["title"]
    role = max((_role_match(title, r) for r in roles if r), default=0.0)
    wanted = [s for s in offer["skills"] if candidate.normalize(s)]
    if wanted:
        had = sum(1 for s in wanted if has_skill(s, skills))
        skill = had / len(wanted)
    else:
        skill = 0.3  # nothing to go by
    title_words = set(candidate.normalize(title + " " + " ".join(
        offer["skills"])).split())
    keywords = [candidate.normalize(k) for k in wishes.get("keywords") or []]
    keyword = 1.0 if any(k and set(k.split()) <= title_words
                         for k in keywords) else 0.0
    if not roles:
        return round(0.6 * skill + 0.4 * keyword, 3)
    return round(0.45 * role + 0.35 * skill + 0.2 * keyword, 3)


# Who may apply, at a title's end: "(k/m)", "(m/f/d)", "f/m/x".
GENDERS = re.compile(r"\(?\b[kmfdx](?:\s*/\s*[kmfdx]){1,3}\b\)?", re.I)


def offer_key(offer):
    """What tells one job from another: the company's words, the title's
    (in any order, without who may apply)."""
    company = frozenset(candidate.normalize(offer.get("company")).split())
    title = frozenset(candidate.normalize(GENDERS.sub(" ", str(
        offer.get("title") or ""))).split())
    return company, title


def same_key(a, b):
    """Whether two offer_key()s are the same job: the same title, and the
    same company, even if one's name is longer ("Antal" and "Antal Sp.
    z o.o.", "Antal Poland")."""
    return bool(a[1]) and a[1] == b[1] and bool(a[0]) and bool(b[0]) and \
        (a[0] <= b[0] or b[0] <= a[0])


def same_offer(a, b):
    """The same job posted twice, on one portal or two (perhaps for
    another city): see same_key()."""
    return same_key(offer_key(a), offer_key(b))
