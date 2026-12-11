import sys


class ProgressReporter:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled

    def print_progress(self, check_name: str, current: int, total: int) -> None:
        if not self.enabled:
            return
        pct = (current / total * 100) if total > 0 else 100.0
        line = f"\r[{check_name}] {current}/{total} ({pct:.0f}%)"
        sys.stdout.write(line)
        sys.stdout.flush()

    def print_done(self, check_name: str, extra: str = "") -> None:
        if not self.enabled:
            return
        line = (
            f"\r[{check_name}] Done \u2713 {extra}\n"
            if extra
            else f"\r[{check_name}] Done \u2713\n"
        )
        sys.stdout.write(line)
        sys.stdout.flush()
