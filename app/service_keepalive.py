"""Keep-alive foreground service so the agent keeps running with the screen off."""
from __future__ import annotations

import time


def main() -> None:
    try:
        from jnius import autoclass  # type: ignore

        PythonService = autoclass("org.kivy.android.PythonService")
        service = PythonService.mService
        if service is not None:
            service.startForeground(1, service.getNotification())  # type: ignore[attr-defined]
    except Exception:
        pass
    while True:
        time.sleep(30)


if __name__ == "__main__":
    main()
