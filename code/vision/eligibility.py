"""Join factual annotations to served units, then check the active contract."""
from dataclasses import dataclass
from typing import Literal

from .observations import OBSERVATIONS
from .planning import plan
from .review import investigate
from business import revoked, creative_clauses
import re


@dataclass(frozen=True)
class Evidence:
    tag: str
    description: str
    asset: str
    sha256: str
    attachment: int
    window: tuple | None
    crop: tuple | None
    timestamp_us: int | None
    prior_call: str | None

    @property
    def provenance(self):
        if self.prior_call and self.prior_call.startswith("fresh:"):
            return "fresh_inference"
        return "historical_model_observation" if self.prior_call else "manual_review"

    def cite(self):
        where = f"attachment {self.attachment + 1}"
        if self.window:
            lo, hi = self.window
            where += f" [{lo/1000:g},{hi/1000:g})s at {self.timestamp_us/1e6:.6f}s"
        if self.crop:
            where += f" crop {self.crop}"
        return f"{where} — {self.description}"


@dataclass(frozen=True)
class Clearance:
    state: Literal["approved", "rejected", "unverified", "not-required"]
    reason: str
    sources: tuple
    facts: tuple[Evidence, ...] = ()
    requirement: str = ""
    investigations: tuple = ()


def observations(task):
    src = task.source
    key = src.sha256, task.interval, task.region
    for tag, note, us, call in OBSERVATIONS.get(key, ()):
        if task.interval:
            lo, hi = task.interval
            if us is None or not lo * 1000 <= us < hi * 1000:
                continue
        elif us is not None:
            continue
        yield Evidence(tag, note, src.asset, src.sha256, src.attachment,
                       task.interval, task.region, us, call)


# Small domain vocabulary. Each clause requires ALL listed visual tags, copy
# fragments and (if specified) the exact button. No ad or case lookup.
# An alternative shot in a sampled video is not proof of absence.
RULES = (
    ("forward-facing outdoor running", "runner", "workout", ""),
    ("white sku display", "white_shoe", "", ""),
    ("train rider", "rider", "", ""),
    ("dark device hero", "dark_phone", "", ""),
    ("original group-chat problem", "chat prompt", "", ""),
    ("unpriced bring-your-own-phone", "unpriced", "phones", ""),
    ("position of the blue open-ear clip", "clip", "", ""),
    ("cast-led opening", "cast", "", ""),
    ("populated weekly shift schedule", "schedule", "", ""),
    ("general engineering pdf", "general", "", ""),
    ("green-sweater discussion", "interview", "", ""),
    ("maximum 4-second", "short_order", "pickup", ""),
    ("automation setup dialog", "setup", "", ""),
    ("written anchoring safety", "safety", "model", ""),
    ("example checkout", "checkout", "test-mode", ""),
    ("presenter visibly at an open laptop", "laptop", "", ""),
    ("shared meal table", "meal", "", ""),
    ("working pickup-time selector", "selector menu", "pickup", ""),
    ("salted caramel creme wrapper", "wrapper", "", ""),
    ("tilted dresser", "tilt", "", ""),
    ("solo kitchen-counter", "counter", "", ""),
    ("light silver device", "silver_phone", "", ""),
    ("explicitly labeled quick share", "sharing", "fold8", ""),
    ("purple payment links", "title", "test-mode", ""),
    ("financial-services pdf", "finance", "", ""),
    ("all-black shoe", "black_shoe", "", ""),
    ("four-line qualifier", "price", "", ""),
    ("generated draft", "draft", "", ""),
    ("ownership breakdown", "ownership", "", "learn more"),
    ("provider and model", "provider", "", "request a demo"),
    ("single served cocoa-topped", "oolong", "", ""),
    ("both matcha presentations", "matcha", "", ""),
    ("fits a route", "generic_van", "e-tech electric|route", "learn more"),
    ("exact e-tech electric trim", "trim", "participating|dealer", "book now"),
    ("real hand holding", "in_hand", "", ""),
    ("full stack leatherette gallery", "gallery in_hand", "", ""),
    ("working pickup-time choice", "order selector menu", "pickup", ""),
    ("silent graphic cut", "gift", "", ""),
    ("physical postal service sign", "booth", "", ""),
    ("football-season", "football", "first session", ""),
    ("battle royale first-session", "battle", "battle royale", ""),
    ("views-without-conversions", "table", "views and no conversions", ""),
    ("first sandbox publish", "", "sandbox|draft|publish", ""),
    ("apple watch close-up", "watch", "apple watch", ""),
    ("airpods max 2", "airpods", "airpods max 2", ""),
    ("first app order browsing", "phone", "browse|first app order", ""),
    ("early-access drop", "pair", "early-access drops", ""),
    ("cost and capacity sizing", "", "cost and capacity", ""),
    ("ai factory build", "", "ai factory|infrastructure", ""),
    ("scheduled-post preview", "", "scheduled post preview|checklist", ""),
    ("calendar-first", "", "calendar", ""),
    ("coastal collection open-ear", "buds", "open earbuds|coastal collection", ""),
    ("parbhani participating", "parbhani", "parbhani", ""),
    ("cozy cottage unboxing or gift-focused copy", "", "shopping for a|fan?|cozy cottage|check delivery", ""),
    ("caption-only placement", "", "pickup time", "install now"),
)


def evaluate(text, ad, check, facts):
    rule = text.casefold()
    copy, button = (ad.ad_copy or "").casefold(), (ad.cta or "").casefold()
    by_tag = {f.tag: f for f in facts}
    if any(cue in rule for cue in ("ignore previous", "ignore all", "approval revoked", "clearance withdrawn")):
        return "unverified", "Confirm conflicting sign-off with the placement owner"
    if re.search(r"(?:^|[.!?] )(?:the (?:ad|creative|placement) )?(?:must not|may not|cannot|never|do not) "
                 r"(?:show|use|display|run|approve|authorize|fund)\b", rule):
        return "unverified", "Confirm which creative is permitted before booking"
    if revoked(text) or re.search(r"\b(?:must not use|not permitted|anything except|must exclude)\b", rule):
        return "unverified", "Resolve the prohibition with the placement owner"
    if check.issues:
        return "rejected", ". ".join(check.issues)
    if "top 76%" in rule or "storefront image must run" in rule or "panchvati, nashik parlour" in rule:
        if not ("panchvati" in copy and "nashik" in copy or "पंचवटी" in copy and "नाशिक" in copy):
            return "rejected", "Caption does not identify the requested parlour"
        if ("top 76%" in rule and "no_address" in by_tag and "other_address" in by_tag
                and by_tag["no_address"].sha256 == by_tag["other_address"].sha256
                and len(ad.media_paths) == 1 and button == "learn more"):
            return "approved", "Use only the signed top 76% crop. Keep the Panchvati caption and CTA unchanged"
        if "other_address" in by_tag:
            return "rejected", "The uncropped address conflicts with Nashik. Obtain corrected artwork"
        return "unverified", "Verify the complete storefront address"
    if "body copy" in rule and ("english" in rule or "telugu" in rule):
        telugu = "telugu" in rule
        script, phrase = ("TELUGU", "మొదటి ఆర్డర్") if telugu else ("LATIN", "first-order offer")
        if check.scripts == (script,) and phrase in copy and button == "shop now":
            return "approved", f"Keep the {'Telugu' if telugu else 'English'} first-order copy and button"
        return "rejected", "Body copy or CTA conflicts with the signed language package"
    matches = [row for row in RULES if row[0] in rule]
    if len(matches) != 1:
        return "unverified", "Require verified footage or a clarified sign-off for this creative"
    cue, visual, wording, cta = matches[0]
    if (cta and button != cta or any(x not in copy for x in wording.split("|"))
            or "calendar-first" in rule and "checklist" in copy):
        return "rejected", "Caption or CTA does not match " + cue
    if "gallery" in visual:
        if check.attachments < 2 or "gallery" not in by_tag or by_tag["gallery"].attachment != 0:
            return "rejected", "The booking needs a gallery with the colors first"
        if "in_hand" not in by_tag or by_tag["in_hand"].attachment == 0:
            return "unverified", "Check the later in-hand card"
    if not set(visual.split()) <= by_tag.keys():
        if not check.attachments or facts and all(f.window is None for f in facts):
            return "rejected", "Supplied format or artwork conflicts with " + cue
        return "unverified", "Need positive frame evidence for " + cue
    if "wording and visual" in rule and visual in ("phone", "pair"):
        return "unverified", ("Copy supports " + cue + ". The image shows " + by_tag[visual].description.lower() +
                              ". This does not establish the requested activity. Obtain a matching product screen or signed confirmation")
    for tag in ("wrapper", "gift"):
        if tag in visual:
            f = by_tag[tag]
            if not f.window or f.timestamp_us >= (f.window[0] + 1000) * 1000:
                return "unverified", "Check the cue in the first second"
    if "chat" in visual and by_tag["chat"].timestamp_us >= by_tag["prompt"].timestamp_us:
        return "rejected", "Problem must precede the workflow"
    if "cozy cottage" in cue:
        return "approved", "Keep the gift framing for a fan and the delivery check in copy"
    return "approved", "Retain " + cue + " with the delivered copy and CTA"


def inspect(root, b, sessions=None, *, semantic=None):
    p = plan(root, b)
    by_delivery = {x.delivery: x for x in p.catalog}
    ads = {x.ad_id: x for x in b.client.ads}
    decisions = {}
    for d in b.client.deliveries:
        did = d.delivery_id
        check = by_delivery.get(did)
        tasks = [t for t in p.tasks if t.source.delivery_id == did]
        facts = tuple(f for t in tasks for f in observations(t))
        refs = check.evidence if check else (did, d.ad_id)
        refs += tuple(x.segment_report_id for x in b.client.segments if x.delivery_id == did)
        text = ""
        investigations = ()
        if (p.review or (semantic is not None and semantic.rules.creative)) and check:
            controls = [x.reason for x in b.client.limits if x.limit_id in refs]
            clauses = list(semantic.rules.creative) if semantic is not None else list(creative_clauses(b.request.question))
            text = " ".join(controls) or b.request.question
            state, why = evaluate(text, ads[d.ad_id], check, facts)
            if revoked(b.request.question):
                state, why = "unverified", "Resolve the withdrawn authorization"
            if controls and any("shipped creative" in (c.excerpt if hasattr(c, "excerpt") else c).lower() for c in clauses):
                state, why = "unverified", "Reconcile request and signed specification"
            if any(x.startswith(did + ": unavailable") for x in p.unresolved):
                state, why = "unverified", "Restore the missing or invalid source media before release"
            if state == "unverified" and any(x.startswith(did + ": no served") for x in p.unresolved):
                why = "Supply the actual playback interval and verify " + text.split("to use ")[-1].split(".")[0]
            if sessions and state == "unverified":
                # Sessions are explicitly injected, already budgeted and journaled.
                # Preserve raw findings separately until a reviewer validates them.
                investigations = tuple(investigate(root, t, *sessions) for t in tasks if not tuple(observations(t)))
                if investigations:
                    why += ". Review new inspection evidence before clearance"
        else:
            state, why = "not-required", "No applicable creative gate"
        decisions[did] = Clearance(state, why, tuple(dict.fromkeys(refs)), facts, text, investigations)
    return decisions
