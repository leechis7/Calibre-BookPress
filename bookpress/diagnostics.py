"""Serializable outcomes shared by the command line and the Calibre worker."""

from .profiles import PROFILES


class CompressionError(ValueError):
    def __init__(self, code, message, stage="preflight", attempts=()):
        super().__init__(message)
        self.code = code
        self.stage = stage
        self.attempts = attempts


def failure(error):
    if hasattr(error, "code") and hasattr(error, "stage"):
        return error.code, error.stage
    if isinstance(error, TimeoutError):
        return "timeout", "worker"
    if isinstance(error, OSError):
        return "io_error", "io"
    if isinstance(error, (RuntimeError, ImportError)):
        return "worker_error", "worker"
    for marker, code in (("DRM", "drm"), ("서명", "signed"), ("암호화", "encrypted"),
                         ("손상", "damaged"), ("원본이 변경", "source_changed"),
                         ("지원", "unsupported_feature"), ("양식", "form"),
                         ("열기 동작", "open_action"), ("태그", "tags")):
        if marker in str(error):
            return code, "preflight"
    return "invalid_input", "preflight"


def error_event(error, fmt, requested):
    code, stage = failure(error)
    return dict(format=fmt, requested_mode=requested, selected_mode=None, action="keep_original",
                stage=stage, code=code, error=str(error) or type(error).__name__, reduction=0.0,
                attempts=getattr(error, "attempts", ()))


def selection(mode, note=None, attempts=()):
    return {"selected_mode": mode, "note": note, "attempts": tuple(attempts)}


def mode_label(mode):
    return PROFILES[mode].label if mode in PROFILES else "원본 유지"
