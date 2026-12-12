"""Local images and video samples from cutoff-filtered delivery records."""
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import av
from PIL import Image, ImageOps, __version__ as pillow_version

from models import EvidenceBundle

EXTRACTION = f"pts-ceil-v1/av-{av.__version__}/pillow-{pillow_version}/png-rgb"
Box = tuple[int, int, int, int]


class NoFrameError(ValueError):
    """The requested time was valid, but no later frame started inside playback."""


@dataclass(frozen=True)
class Source:
    case_id: str
    delivery_id: str
    ad_id: str
    attachment: int
    asset: str
    sha256: str
    segments: tuple[tuple[int, int, str], ...]


@dataclass(frozen=True)
class Sample:
    source: Source
    size: tuple[int, int]
    region: Box
    requested_ms: int | None
    pts: int | None
    time_base: str | None
    timestamp_us: int | None
    png: bytes


def _path(root, asset):
    base = Path(root).resolve() / "media"
    path = (base.parent / asset).resolve()
    if not path.is_relative_to(base) or path.suffix.lower() not in (".jpg", ".mp4"):
        raise ValueError("Unrecognized local asset")
    return path


def sources(root, bundle: EvidenceBundle, delivery_id: str, *, peer=False):
    records = bundle.peers if peer else bundle.client
    delivery, = (d for d in records.deliveries if d.delivery_id == delivery_id)
    ad, = (a for a in records.ads if a.ad_id == delivery.ad_id)
    segments = tuple(sorted((s.segment_start_ms, s.segment_end_ms, s.segment_report_id)
                            for s in records.segments if s.delivery_id == delivery_id))
    if any(start < 0 or end <= start for start, end, _ in segments):
        raise ValueError("Invalid segment")
    result = []
    for i, asset in enumerate(ad.media_paths):
        digest = sha256(_path(root, asset).read_bytes()).hexdigest()
        result.append(Source(bundle.request.case_id, delivery_id, ad.ad_id, i, asset, digest, segments))
    return tuple(result)


def _read(root, source):
    data = _path(root, source.asset).read_bytes()
    if sha256(data).hexdigest() != source.sha256:
        raise ValueError("Asset changed since indexing")
    return BytesIO(data)


def _sample(source, image, region=None, requested=None, frame=None):
    w, h = image.size
    box = region if region is not None else (0, 0, w, h)
    x, y, right, bottom = box
    if not (0 <= x < right <= w and 0 <= y < bottom <= h):
        raise ValueError("Crop outside original image")
    out = BytesIO()
    pixels = image.crop(box).convert("RGB")
    pixels.info.clear()
    pixels.save(out, "PNG")
    pts = tb = us = None
    if frame is not None:
        pts, tb = frame.pts, str(frame.time_base)
        us = round(pts * frame.time_base * 1_000_000)
    return Sample(source, (w, h), box, requested, pts, tb, us, out.getvalue())


def still(root, source, region: Box | None = None):
    with Image.open(_read(root, source)) as raw:
        return _sample(source, ImageOps.exif_transpose(raw), region)


def windows(source):
    # Adjacent segments form one window. A gap may never be bridged.
    intervals = []
    for lo, hi, _ in source.segments:
        if intervals and intervals[-1][1] >= lo:
            intervals[-1][1] = max(intervals[-1][1], hi)
        else:
            intervals.append([lo, hi])
    return tuple((lo, hi) for lo, hi in intervals)


def window(source, at_ms):
    for lo, hi in windows(source):
        if lo <= at_ms < hi:
            return lo, hi
    raise ValueError("Outside confirmed playback")


def _decode(root, source, lo, hi):
    with av.open(_read(root, source), format="mp4") as video:
        for frame in video.decode(video=0):
            if frame.pts is None:
                raise ValueError("Missing original presentation timestamp")
            ms = frame.pts * frame.time_base * 1000
            if ms >= hi:
                break
            if ms >= lo:
                yield ms, frame


def frame_at(root, source, at_ms: int, region: Box | None = None):
    """First presented frame at or after the target, within the same played interval."""
    if type(at_ms) is not int:
        raise ValueError("Expected integer milliseconds")
    _, hi = window(source, at_ms)
    for _, frame in _decode(root, source, at_ms, hi):
        return _sample(source, frame.to_image(), region, at_ms, frame)
    raise NoFrameError("No subsequent frame inside playback")


def clip(root, source, at_ms: int):
    """Optional silent MP4 context for one continuous window. Never used for citations."""
    lo, hi = window(source, at_ms)
    output = BytesIO()
    with av.open(output, "w", format="mp4") as writer:
        stream = None
        for ms, frame in _decode(root, source, lo, hi):
            if stream is None:
                stream = writer.add_stream("libx264")
                stream.width, stream.height = frame.width, frame.height
                stream.pix_fmt = "yuv420p"
                stream.codec_context.time_base = Fraction(1, 1_000_000)
                origin = ms
            frame.pts = round((ms - origin) * 1000)
            frame.time_base = stream.codec_context.time_base
            writer.mux(stream.encode(frame))
        if stream is None:
            raise ValueError("No frames in playback")
        writer.mux(stream.encode())
    return output.getvalue()
