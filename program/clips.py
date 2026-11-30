from dataclasses import dataclass

from storage import MAX_INTEGER


@dataclass(frozen=True)
class ApprovedClip:
    clip_id: str
    origin: str
    content: str


def resolve_approved_clip(load_clip, clip_id):
    if not isinstance(clip_id, str) or not clip_id:
        raise ValueError('clip_id must be a nonempty string')
    clip = load_clip(clip_id)
    if clip is None:
        raise ValueError(f'clip is not approved: {clip_id}')
    return clip


def validate_duration(value):
    if type(value) is not int or not 1 <= value <= MAX_INTEGER:
        raise ValueError('duration must be a positive integer in the tick range')
    return value
