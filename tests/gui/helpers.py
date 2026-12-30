"""Shared by the window tests."""

import time


def pump_until(app, cond, seconds=30.0):
    """Run the window until cond() holds. Returns as soon as it does; the long limit is
    for slow machines (CI runners scanning every new file), not a wait."""
    end = time.time() + seconds
    while time.time() < end and not cond():
        app.win.update()
        time.sleep(0.02)
    return cond()
