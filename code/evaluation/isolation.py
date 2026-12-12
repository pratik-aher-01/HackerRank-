"""Re-evaluate the postal question without any related pixels in the same request."""
from .visual_pilot import pilot
from .visual_reference import check_inputs, REFERENCE, _normal
from vision.evidence import inspect
from vision.providers import Failure, Provider
from dataclasses import asdict
import time


def compare_shop(archive, provider, cache):
    targets = dict(pilot(archive))["shop"]
    check_inputs("shop", targets)
    results = {}
    # The historical control is read-only and must never trigger a grouped request.
    grouped = inspect(archive.root, Provider(provider.name), targets, cache)
    for label, index in (("crop", 2), ("full", 1)):
        expected = REFERENCE["shop"][index][2]

        def check(obs):
            return {"state": obs.state, "match": obs.state == ("visible" if expected else "not_seen")
                    and _normal(obs.text) == _normal(expected),
                    "repeated_full_code": not expected and obs.text == REFERENCE["shop"][1][2]}

        original = grouped.observations[index]
        results[label] = {"grouped": check(original)}
        try:
            single = inspect(archive.root, provider, (targets[index],), cache)
        except Failure as error:
            results[label].update(error=error.category, usage=asdict(error.usage) if error.usage else None)
            provider.stopped = True
            continue
        results[label].update(isolated=check(single.observations[0]), cached=single.cached,
                              usage=asdict(single.usage))
        if not single.cached and provider.remaining and label == "crop":
            time.sleep(12)
    return results
