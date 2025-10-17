import machine
import time

class DeepSleepManager:
    """
    Handles deep sleep cycles, boot counting, and wake diagnostics.
    """

    def __init__(self, verbose=False):
        """
        Args:
            verbose (bool): Enable console output for debugging.
        """
        self.verbose = verbose
        self.rtc = machine.RTC()
        self.boot_count = self._load_boot_count()
        self._on_wake = None

    def _load_boot_count(self) -> int:
        """
        Load and increment the boot count stored in RTC memory.
        """
        try:
            mem = self.rtc.memory()
            count = int(mem.decode()) if mem else 0
        except Exception:
            count = 0
        count += 1
        try:
            self.rtc.memory(str(count).encode())
        except Exception as e:
            if self.verbose:
                print("Warning: unable to store boot count:", e)
        return count

    def show_status(self):
        """
        Print diagnostic info about reset and wake reason.
        """
        if not self.verbose:
            return
        reset_cause = getattr(machine, "reset_cause", lambda: None)()
        deep_reset = getattr(machine, "DEEPSLEEP_RESET", None)
        wake_reason = getattr(machine, "wake_reason", lambda: None)()
        print("Deep-sleep reset:", reset_cause == deep_reset)
        print("Wake reason:", wake_reason)
        print("Boot count:", self.boot_count)

    def on_wake(self, callback):
        """
        Optional: register a callback executed after wake.
        """
        if callable(callback):
            self._on_wake = callback
            callback(self.boot_count)

    def sleep(self, sleep_hours=6):
        """
        Wait for a short grace period, then enter deep sleep.

        Args:
            sleep_hours (int): Duration to sleep in hours.
        """
        sleep_ms = sleep_hours * 60 * 60 * 1000

        if self.verbose:
            print("Waiting 5 minutes before deep sleep to allow pending logs to be sent to the API...")

        # Provide time for any queued logs or API transmissions to complete.
        time.sleep(5 * 60)

        if self.verbose:
            print(f"Entering deep sleep for {sleep_hours} hours...")
        machine.deepsleep(sleep_ms)
