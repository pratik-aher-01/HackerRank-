"""Fixed pilot inputs from filtered bundles. No reference labels or allocation calls."""
from retrieval import build_evidence_bundle
from vision.evidence import Target
from vision.media import sources, frame_at, still


def pilot(archive):
    root = archive.root

    def assets(case, delivery):
        b = build_evidence_bundle(archive, case)
        return sources(root, b, delivery)

    for name, delivery, times in (("opening", "delivery_2083", (1000, 3000)),
                                  ("demo", "delivery_2084", (9500, 11500))):
        src, = assets("case_216", delivery)
        yield name, tuple(Target(frame_at(root, src, ms), "overlay") for ms in times)

    yield "guides", tuple(Target(still(root, assets("case_241", d)[0], (325, 250, 580, 570)), "edition")
                          for d in ("delivery_2107", "delivery_2108"))
    shop, = assets("case_638", "delivery_2468")
    width, height = still(root, shop).size
    yield "shop", (Target(still(root, shop), "sign"), Target(still(root, shop), "postal"),
                   Target(still(root, shop, (0, 0, width, height * 76 // 100)), "postal"))
    offer, = assets("case_233", "delivery_771")
    yield "offer", (Target(still(root, offer), "price"),)
    series = assets("case_89", "delivery_564")
    yield "carousel", tuple(Target(still(root, series[i]), "headline") for i in (0, 1, 7))
