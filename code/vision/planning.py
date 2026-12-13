"""Map cutoff-filtered records to small visual questions. No funding decisions."""
from dataclasses import dataclass
import re
import unicodedata

from PIL import Image

from measurement import measure
from models import EvidenceBundle
from .media import Source, Box, _path, sources, windows

# Only this vocabulary can reach the provider. Expected answers remain local.
QUESTIONS = {
    "title": "Transcribe prominent superimposed title or headline, preserving the whole phrase.",
    "product": "Identify the displayed product, model, distinctive color and readable variant name.",
    "composition": "Describe the main objects, count, positions, people and visible action briefly.",
    "offer": "Transcribe the price or offer with its units, thresholds and required quantities.",
    "disclaimer": "Transcribe legible small print, exceptions and qualifying conditions.",
    "screen": "Transcribe legible interface labels and describe the current UI step.",
    "edition": "Transcribe the exact edition or audience label printed on the guide cover.",
    "address": "Transcribe the visible store address and postal code.",
    "language": "Identify visible writing systems with a short exact example in each.",
    "button": "Transcribe the visible call-to-action button label.",
}


@dataclass(frozen=True)
class Task:
    source: Source
    topics: tuple[str, ...]
    interval: tuple[int, int] | None = None
    region: Box | None = None
    expected_title: str | None = None
    evidence: tuple[str, ...] = ()

    def identity(self):
        """Planning estimate. Runtime additionally checks pixels, PTS, model and prompt."""
        return self.source.sha256, self.topics, self.interval, self.region


@dataclass(frozen=True)
class CatalogCheck:
    delivery: str
    ad: str
    cta: str | None
    scripts: tuple[str, ...]
    attachments: int
    evidence: tuple[str, ...]
    issues: tuple[str, ...]
    state: str


@dataclass(frozen=True)
class Plan:
    case: str
    review: bool
    tasks: tuple[Task, ...]
    catalog: tuple[CatalogCheck, ...]
    unresolved: tuple[str, ...]


def topics_for(text):
    """Conservative routing, never a determination that a requirement is met."""
    signals = {
        "address": ("storefront", "store address", "address visible", "postal code", "parlour"),
        "edition": ("edition", "guide", "pdf"),
        "screen": ("screen", "checkout", "workflow", "dialog", "setup", "selector", "schedule"),
        "offer": ("price", "offer", "discount", "per line", "incentive"),
        "disclaimer": ("qualifier", "disclaimer", "fine print", "terms apply", "monthly price"),
        "button": ("button", "cta", "call to action"),
        "language": ("language", "translation", "telugu", "marathi", "english"),
        "product": ("sku", "color", "colour", "product", "trim", "flavor", "device", "cup"),
    }
    text = text.casefold()
    fields = {name for name, cues in signals.items()
              if any(re.search(r"\b" + re.escape(cue) + r"s?\b", text) for cue in cues)}
    if "address" in fields:
        return ("address", "language")
    if "edition" in fields:
        return ("edition", "title")
    fields.update(("title", "composition"))
    return tuple(sorted(fields))


def _scripts(text):
    # Script is observable locally. Latin script alone cannot establish English.
    return tuple(sorted({unicodedata.name(c, "UNKNOWN").split()[0] for c in text if c.isalpha()}))


def _intent(q, controls, comparisons):
    experiment = any("verify the treatment" in x.changed_element.lower() for x in comparisons)
    from business import creative_clauses
    required = experiment or any(creative_clauses(q)) or any(cue in controls for cue in (
        "signed trafficking handoff", "cross-check this unit", "only cleared render"))
    advice = any(cue in q for cue in ("peer creative", "brief for one new", "draft creative question",
                 "separate test slot", "opening-shot", "cite the detail", "timestamp", "video experiment",
                 "booth cut", "model-check opening", "test that surfaces", "general guide",
                 "general-guide rollout"))
    return required, advice


def plan(root, bundle: EvidenceBundle) -> Plan:
    r, client = bundle.request, bundle.client
    q = r.question.casefold()
    metrics = {m.delivery_id: m for m in measure(bundle)}
    selected = {k for m in metrics.values() for k in m.restrictions.sources}
    limits = {x.limit_id: x.reason for x in client.limits if x.limit_id in selected}
    review, advice = _intent(q, " ".join(limits.values()).lower(), client.comparisons)
    tasks, checks, gaps = [], [], []
    # A copy experiment can be evaluated from catalog fields alone.
    if not (review or advice or client.comparisons):
        return Plan(r.case_id, False, (), (), ())
    for peer, records in ((False, client), (True, bundle.peers)):
        if peer and not (advice and ("peer" in q or "brief for" in q)):
            continue
        for d in records.deliveries:
            did = d.delivery_id
            scope = next(s for s in records.scopes if s.scope_id == d.scope_id)
            if not peer and not scope.eligible:
                continue
            if peer and "delivery_" in q and did not in re.findall(r"\bdelivery_\d+\b", q):
                continue
            ad = next(x for x in records.ads if x.ad_id == d.ad_id)
            rows = [x for x in records.comparisons if x.delivery_id == did]
            controls = [] if peer else [s for s in metrics[did].restrictions.sources if s in limits]
            evidence = (r.case_id, d.scope_id, did, d.ad_id, *controls, *(x.comparison_id for x in rows))
            current = " ".join(limits[k] for k in controls).lower()
            draft = re.search("draft creative question is ‘([^’]+)’", q)
            focus = current.split("the approved package")[0] if review and current else (
                draft[1] if draft else q)
            if rows:
                focus += " " + " ".join(x.changed_element.lower() for x in rows)
            issues = []
            if "exactly one image" in current and len(ad.media_paths) != 1:
                issues.append("Attachment count conflicts with the signed single-image requirement")
            if "caption-only placement" in current and ad.media_paths:
                issues.append("The signed placement excludes attachments")
            scripts = _scripts(ad.ad_copy or "")
            if "telugu body copy" in current and "TELUGU" not in scripts:
                issues.append("The delivered caption contains no Telugu script")
            segments = [s for s in records.segments if s.delivery_id == did]
            maximum = re.search(r"maximum (\d+)-second", current)
            if maximum and segments:
                duration = max(s.segment_end_ms for s in segments) - min(s.segment_start_ms for s in segments)
                if duration > int(maximum[1]) * 1000:
                    issues.append("Playback span exceeds the signed slot")
                    evidence += tuple(s.segment_report_id for s in segments)
            checks.append(CatalogCheck(did, ad.ad_id, ad.cta, scripts, len(ad.media_paths),
                                       evidence, tuple(issues), "contradicted" if issues else "observed"))
            peer_only = not peer and "idea from the peer creative" in q
            if issues or peer_only or not (review or advice) or "caption-only placement" in current:
                continue
            if not peer and metrics[did].restrictions.ceiling_usd is None:
                gaps.append(f"{did}: conflicting limits")
                continue
            if not ad.media_paths:
                continue
            if "body copy" in current and ("english" in current or "telugu" in current):
                gaps.append(f"{did}: verify catalog language separately from the artwork")
                continue
            fields = topics_for(focus)
            # A quoted title is only a local comparison target, never a prompt hint.
            title = re.search(r'[“"]([^”"]+)[”"] (?:introduction|proposition)', current)
            label = re.search(r"explicitly labeled ([^.]+)", current)
            anchor = (title or label)[1] if title or label else None
            crop = re.search(r"\btop (\d{1,2})%", current or q)
            try:
                assets = sources(root, bundle, did, peer=peer)
            except (OSError, ValueError):
                gaps.append(f"{did}: unavailable or invalid media")
                continue
            for src in assets:
                if src.asset.lower().endswith(".mp4"):
                    if not src.segments:
                        gaps.append(f"{did}: no served video interval")
                    for lo, hi in windows(src):
                        if "first second" in current:
                            hi = min(hi, lo + 1000)
                        tasks.append(Task(src, fields, (lo, hi), expected_title=anchor, evidence=evidence))
                else:
                    tasks.append(Task(src, fields, evidence=evidence))
                    if crop and int(crop[1]) > 0:
                        with Image.open(_path(root, src.asset)) as im:
                            region = (0, 0, im.width, im.height * int(crop[1]) // 100)
                        tasks.append(Task(src, fields, region=region, evidence=evidence))
    return Plan(r.case_id, review, tuple(tasks), tuple(checks), tuple(dict.fromkeys(gaps)))
