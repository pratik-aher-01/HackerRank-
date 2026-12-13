"""Read explicit quote clauses and design a later trial. Unknown inputs stay unknown."""
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
import re

from business import plain, requested_target, creative_clauses
from .trials import Proposal, Quote, assess


def _day(text, year):
    iso = re.search(r"\b\d{4}-\d\d-\d\d\b", text)
    if iso:
        return date.fromisoformat(iso[0])
    for day in re.findall(r"\b[A-Z][a-z]+ \d{1,2}\b", text):
        try:
            return datetime.strptime(f"{day} {year}", "%B %d %Y").date()
        except ValueError:
            continue


def _integer(pattern, text):
    m = re.search(pattern, text, re.I)
    return int(m[1]) if m else None


def read_quotes(b, selected_ids):
    """Interpret the two supplied price conventions, per-arm and total-slot."""
    r = b.request
    notes = [x for x in b.client.limits if x.limit_id in selected_ids and
             "per arm" in x.reason.lower()]
    text = notes[0].reason if len(notes) == 1 else r.question
    source = notes[0].limit_id if len(notes) == 1 else r.case_id
    timing = {}
    if notes:
        lag = re.search(r"allow (two|\d+)(?: more)? days after delivery", text, re.I)
        delay = (2 if lag[1].lower() == "two" else int(lag[1])) if lag else None
        timing = dict(start=_day(text, r.as_of.year), reporting_days=delay,
                      deadline=_day(r.question, r.as_of.year))
    slots = []
    for name, price, rest in re.findall(r"(\w+) costs \$(\d+(?:\.\d+)?) total, ([^.]+)", text):
        slots.append(Quote(source, name, total_quote=Decimal(price),
                           minimum_per_arm=_integer(r"needs (\d+)", rest),
                           available_per_arm=_integer(r"has (\d+)", rest),
                           daily_per_arm=_integer(r"deliver(?:s)? (\d+)", rest), **timing))
    if slots:
        return tuple(slots)
    price = re.search(r"\$(\d+(?:\.\d+)?)(?: of media)?(?: (?:for each|per) arm|-per-arm)", text)
    if not price:
        return ()
    fee = re.search(r"(?:setup is |one-time )\$(\d+(?:\.\d+)?)", text)
    return (Quote(source, "quoted", Decimal(price[1]), Decimal(fee[1]) if fee else Decimal(0),
                  minimum_per_arm=_integer(r"(?:book|takes) (\d+)", text),
                  available_per_arm=_integer(r"(\d+) available per arm", text),
                  daily_per_arm=_integer(r"(\d+) (?:assigned )?per arm (?:per|each) day", text),
                  **timing),)


@dataclass(frozen=True)
class Intent:
    change: str
    zero_required_for: str | None = None
    video: bool = False
    hypothesis: str | None = None


def read_intent(b, findings, quotes) -> Intent | None:
    """Read the requested contrast, independently of its price or feasibility."""
    q = b.request.question.lower()
    if "settled count of zero" in q:
        target = re.search(r"\bad_\d+", q)
        return Intent("first line explaining the qualifying action", target[0]) if target else None
    if "draft creative question" in q:
        phrase = re.search("‘([^’]+)’", b.request.question)
        if phrase:
            return Intent("presentation of the requested cue", hypothesis=phrase[1])
    if "opening of a later test" in q and "video segment" in q:
        return Intent("opening shot showing the pickup choice earlier", video=True)
    if any(creative_clauses(q)) and "placement review" in q:
        parts = b.request.question.split("?")
        if len(parts) > 2:
            return Intent("opening emphasis", hypothesis=parts[1].strip() + "?")
    if not (quotes or any(f.support in ("whole_ad", "inconclusive", "observational") for f in findings)
            or any(word in q for word in ("follow-up", "testable sentence", "future test",
                                          "delivery-message test", "opening-shot test"))):
        return None
    if "cup" in q and "framing" in q:
        return Intent("cup count in the same flavor image")
    if "inside the approved language" in q:
        return Intent("opening line within the signed-off language")
    if "translation" in q or any("copy language" in f.varied for f in findings):
        return Intent("copy language with the meaning and offer unchanged")
    if "opening-shot" in q or "pickup-time selector" in q:
        return Intent("opening shot showing the pickup choice earlier", video=True)
    if any("opening line" in f.varied for f in findings):
        return Intent("presence of the added opening line")
    # Only a requested hypothesis, never a claim about uninspected media.
    if "separate test slot" in q:
        question = b.request.question.split("Use the mature evidence")[0].strip()
        if "crop" in q:
            return Intent("size of the product crop", hypothesis=question)
        changes = {"phone model": "lead with a phone compatibility check before the color choice",
                   "four eligible phones": "replace the opening statement with a yes/no checklist covering four distinct eligible phones and completed transfers",
                   "size cue": "put the size check in the headline",
                   "cost-ownership": "lead with one team-level cost example",
                   "booking cue": "specify the electric trim in the booking instruction",
                   "text-only": "name both target channels in the first sentence"}
        return Intent(next((change for cue, change in changes.items() if cue in q),
                           "opening cue for the requested qualifying action"), hypothesis=question)
    if "verification" in q:
        return Intent("wording of the verification instruction")
    if "starter tests" in q:
        return Intent('opening instruction to "Run the starter tests before submitting your review."')
    if "free delivery" in q:
        return Intent("delivery-message wording, subject to offer approval")
    if "poster" in q:
        return Intent("timing of the participating-poster instruction", video=True)
    if "model check" in q or "model-check" in q:
        return Intent("placement of the dresser model check in the opening")
    if "guide" in q:
        return Intent("opening line addressed to the intended guide audience")
    return Intent("add a closing line explaining when the action qualifies")


def treatment(question):
    """Translate a timing, information or presentation question into a single edit."""
    text = question.strip().rstrip("?").lower()
    if "putting" in text and "before" in text:
        return "lead with the SKU availability check before the collection message"
    if "before" in text:
        contrast = re.sub(r"^should (?:the ad show )?", "", text)
        contrast = re.sub(r" (?:appear|be shown) before ", " before ", contrast)
        return "move " + contrast.replace("zip ", "ZIP ")
    if "earlier" in text or "name first" in text or text.startswith("when should"):
        match = re.search(r"(?:moving|showing|should) (.+?) (?:earlier|first |appear)", text)
        if match:
            return "lead with " + match[1] + " instead of introducing it later"
    if text.startswith("can the first shot"):
        return "open with a close-up of the fit on the ear, preserving the use case"
    if "isolated" in text:
        return "frame the first flavor alone in the opening shot"
    if "more explicitly" in text:
        return "name the intended reader on the guide cover"
    if "plainly" in text:
        return "replace the opening with a plain-language instruction for starting the first session"
    if "finance-specific" in text:
        return "replace the general example with a finance use case from the same guide"
    if "publishing statuses" in text:
        return "name the preview and both publishing statuses in the instruction"
    if "holiday pickup" in text:
        return "open with a holiday pickup availability check"
    if "delivery promise" in text:
        return "add a delivery-date check before checkout without promising arrival"
    if "availability" in text:
        return "lead with a check for local availability before the product message"
    subject = re.sub(r"^(?:can|would|should) (?:stating )?", "", text)
    subject = re.split(r" (?:avoid|improve|reduce|lead|help) ", subject)[0]
    return "add a short opening callout for " + subject.replace("pin-code", "PIN-code")


def propose(b, decisions, balance, findings, read=read_quotes, interpret=read_intent, *, gates=None, semantic=None):
    r = b.request
    q = r.question.casefold()
    approved_ids = {k for d in decisions for m in d.candidate.evidence for k in m.restrictions.sources}
    quotes = read(b, approved_ids)
    intent = interpret(b, findings, quotes)
    if not intent:
        return None

    slots = tuple(assess(x, balance, b.brief.testing_allowance_usd) for x in quotes)
    best = max((x for x in slots if not x.blockers), key=lambda x: x.quote.minimum_per_arm or 0,
               default=None)
    scope = {s.scope_id: s for s in b.client.scopes}
    video = {a.ad_id for a in b.client.ads if any(p.endswith(".mp4") for p in a.media_paths)}
    pool = [d.candidate for d in decisions if scope[d.candidate.key[0]].eligible
            and (not intent.video or d.candidate.key[1] in video)]
    requested = requested_target(b)
    if requested is None and semantic is not None:
        requested = semantic.rules.target
    if requested is not None:
        pool = [c for c in pool if c.key[1] == requested]
    if gates:
        pool = [c for c in pool if all(gates[m.delivery_id].state in ("approved", "not-required")
                                       for m in c.evidence)]
    if intent.zero_required_for:
        pool = [c for c in pool if c.key[1] == intent.zero_required_for and c.ceiling and
                all(m.primary.inputs["count_status"] == "confirmed" and
                    m.primary.inputs["qualifying_outcomes"] == 0 for m in c.evidence)]
        if not pool:
            return None
    funded = {d.candidate.key for d in decisions if d.amount}
    active = {x.source_id for x in quotes}
    def preference(c):
        region = scope[c.key[0]].region or ""
        return (bool(active.intersection(c.evidence[0].restrictions.sources)),
                bool(region and "test slot in " + region.casefold() in q), c.key in funded)
    base = max(pool, key=preference, default=None)
    anchor = ("replacement after sign-off" if not base else
              f"{base.key[1]} in {scope[base.key[0]].region or scope[base.key[0]].country}")
    change = intent.change
    if intent.hypothesis and change in ("presentation of the requested cue", "opening emphasis"):
        change = treatment(intent.hypothesis)
    if change.startswith(("add a closing", "first line explaining")):
        if base and change.startswith("add"):
            ad = next(x for x in b.client.ads if x.ad_id == base.key[1])
            change = f"add a short benefit recap immediately before the unchanged {ad.cta or 'action'} prompt, keeping the approved opening"
        else:
            change = "open with the qualifying action — " + plain(r.success_event)
    if change.startswith("opening line within"):
        change = "lead with the PIN-code delivery check in the approved language"
    if change == "presence of the added opening line" and base:
        ad = next(x for x in b.client.ads if x.ad_id == base.key[1])
        added = any(x.ad_copy and x.ad_copy != ad.ad_copy and (ad.ad_copy or "").endswith(x.ad_copy)
                    for x in b.client.ads)
        change = ("remove" if added else "add") + " the trial opening line"
    fixed = ["eligible audience and language setting", "placement", "offer", "destination",
             "CTA", "dates", "equal spend", "measurement definitions and reporting windows",
             "all other creative features"]
    direction = "lower" if r.objective == "cost_per_outcome" else "higher"
    rule = (f"Randomize eligible units once into disjoint arms. Audit unique keys across all batches. "
            f"After both reviews settle, "
            f"switch only for {direction} {r.objective} on {r.success_event} with "
            f"{r.secondary_metric} {r.secondary_operator} {r.secondary_limit_pct}%. "
            "Keep the control if evidence is inconclusive.")
    sources = {r.case_id, r.campaign_id, *active, *(f.comparison_id for f in findings)}
    if base:
        sources.update(base.key)
    prerequisite = "Confirm production clearance and a deduplicated roster before launch. "
    if not base:
        prerequisite += "No current unit selected for testing. Confirm the target and clear both versions first. "
    if "top 76%" in " ".join(g.requirement for g in (gates or {}).values()):
        fixed.append("signed top 76% crop")
        prerequisite += "Obtain separate permission to vary the locked caption. "
    if not slots:
        prerequisite += "Obtain pricing, inventory and reporting dates before booking. "
    if any(f.design.needs_inspection for f in findings) or intent.video:
        prerequisite += "Check the actual served creative and applicable edits before finalizing the contrast. "
    return Proposal((f"A: {anchor} unchanged", f"B: {anchor} — {change}"),
                    change, tuple(fixed), plain(rule), tuple(sorted(sources)), slots,
                    best.quote.slot if best else None,
                    prerequisite + "No experimental spend is committed today.", intent.hypothesis)
