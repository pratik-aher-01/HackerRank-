"""Direct visual inspection of the local pilot pixels, recorded before inference.

These are sample-specific transcriptions and main subjects. An empty transcription
means the requested title or code was absent in that sample, not the whole file.
No allocation labels, model responses or provider imports belong here.
"""
import unicodedata

# Original asset SHA-256 prefix, exact displayed timestamp in microseconds,
# visible target text and main object. Stills retain their original crop in the pilot.
REFERENCE = {
    "opening": (("54c9fbf06c62", 1001001, "SAMSUNG presents", "people"),
                ("54c9fbf06c62", 3003003, "", "people")),
    "demo": (("54c9fbf06c62", 9509510, "Quick Share", "phone"),
             ("54c9fbf06c62", 11511512, "", "people")),
    "guides": (("662b7620fa71", None, "API Platform Engineering:", "guide"),
               ("6ebe1c340744", None, "Platform Engineering for Financial Services:", "guide")),
    "shop": (("2ac05aa5357c", None, "Amul अमूल", "storefront"),
             ("2ac05aa5357c", None, "431136", "storefront"),
             ("2ac05aa5357c", None, "", "storefront")),
    "offer": (("c98aa2ebd9fe", None, "$25 mo per line for 4 lines", "phones"),),
    "carousel": (("84641d797047", None, "Stack Leatherette", "phone cases"),
                 ("0d227245fcc8", None, "Simply Timeless", "phone cases"),
                 ("ed3d55f6e5c9", None, "", "phone cases"))
}


def check_inputs(name, targets):
    for target, (digest, timestamp, _, _) in zip(targets, REFERENCE[name], strict=True):
        sample = target.sample
        if not sample.source.sha256.startswith(digest) or sample.timestamp_us != timestamp:
            raise ValueError("Pilot input changed. Review references before inference.")


def _normal(text):
    return "".join(unicodedata.normalize("NFC", text).casefold().split()).rstrip(":.")


def score(name, observations):
    factual = grounded = video = unsupported = uncertain = 0
    for obs, (_, timestamp, text, subject) in zip(observations, REFERENCE[name], strict=True):
        match = (obs.state == ("visible" if text else "not_seen") and
                 _normal(obs.text) == _normal(text))
        factual += int(match) + int(obs.object == subject)
        unsupported += int(obs.state == "visible" and not match)
        unsupported += int(obs.object != "uncertain" and obs.object != subject)
        uncertain += int(obs.state == "uncertain") + int(obs.object == "uncertain")
        if timestamp is not None:
            video += 1
            grounded += int(match and obs.source["timestamp_us"] == timestamp)
    return dict(facts=factual, checked=2 * len(observations), unsupported=unsupported,
                uncertain=uncertain, grounded=grounded, frames=video)
