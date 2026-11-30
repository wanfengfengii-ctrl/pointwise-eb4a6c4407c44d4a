from dataclasses import dataclass

from program.clips import resolve_approved_clip, validate_duration
from storage import MAX_INTEGER


@dataclass(frozen=True)
class SourceSegment:
    source_no: int
    clip_id: str
    origin: str
    content: str
    duration: int


def build_source_sequence(entries, load_clip):
    if not isinstance(entries, list) or not entries:
        raise ValueError('segments must be a nonempty array')
    sources = []
    duration_sum = 0
    for number, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict):
            raise ValueError('each segment must be an object')
        clip = resolve_approved_clip(load_clip, entry.get('clip_id'))
        duration = validate_duration(entry.get('duration'))
        duration_sum += duration
        if duration_sum > MAX_INTEGER:
            raise ValueError('program length exceeds the tick range')
        sources.append(SourceSegment(number, clip.clip_id, clip.origin, clip.content, duration))
    return sources
