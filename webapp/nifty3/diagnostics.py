"""Credential-safe diagnostics for NIFTY3 requests; never expose provider messages."""
import traceback
from pathlib import PurePosixPath


def request_failure(exc, action):
    frames = traceback.extract_tb(exc.__traceback__)
    frame = frames[-1] if frames else None
    source = PurePosixPath(frame.filename.replace('\\', '/')).name if frame else 'unknown'
    line = frame.lineno if frame else 0
    allowed = {'generate', 'preview', 'expiries', 'state', 'config', 'place',
               'execution-status', 'execution-continue', 'performance', 'disable', 'review-start', 'review-prices'}
    operation = action if action in allowed else 'request'
    diagnostic = f'{operation} / {type(exc).__name__} / {source}:{line}'
    kind = type(exc).__name__
    if kind in {'TokenException', 'PermissionException'}:
        advice = 'Kite authentication or permission failed. Reconnect the selected profile in Kite Setup.'
    elif kind in {'NetworkException', 'ConnectionError', 'Timeout', 'ReadTimeout', 'ConnectTimeout'}:
        advice = 'Kite connection failed. Check server connectivity and refresh market data.'
    else:
        advice = 'NIFTY-Research request failed. Report the diagnostic below so the failing step can be corrected.'
    # Submission errors may occur after a broker accepted an order. Never assert
    # that nothing was submitted when the outcome is uncertain.
    suffix = ('Reconcile the saved basket before retrying; an order may already exist.'
              if operation in {'place', 'execution-continue', 'execution-status'}
              else 'No order submission was requested by this operation.')
    return {'error': f'{advice} Diagnostic: {diagnostic}. {suffix}', 'diagnostic': diagnostic}
