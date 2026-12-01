"""Small, dependency-free helpers for restoring a local playback position."""


def _normalise_relative_path(value: object) -> str:
    return str(value or "").strip().replace("\\", "/").casefold()


def find_saved_track_index(tracks: list[dict], saved_relative_path: object) -> int:
    """Find the saved track in a library list; return -1 if it is unavailable."""
    target = _normalise_relative_path(saved_relative_path)
    if not target:
        return -1
    for index, track in enumerate(tracks):
        if _normalise_relative_path(track.get("relative_path")) == target:
            return index
    return -1


def saved_resume_position_ms(
    track_relative_path: object,
    saved_relative_path: object,
    saved_position_ms: object,
    duration_ms: object,
) -> int:
    """Return a safe resume position only for the matching track."""
    track_key = _normalise_relative_path(track_relative_path)
    saved_key = _normalise_relative_path(saved_relative_path)
    if not track_key or track_key != saved_key:
        return 0
    try:
        position = max(0, int(saved_position_ms or 0))
    except (TypeError, ValueError, OverflowError):
        return 0
    try:
        duration = max(0, int(duration_ms or 0))
    except (TypeError, ValueError, OverflowError):
        duration = 0
    # Avoid restoring into the final second, where VLC may immediately end the track.
    if duration > 1000:
        position = min(position, duration - 1000)
    return position
