from time import sleep
from machine import Pin

class SwitchModule:
    """
    Driver for a relay switch module with up to two relays.
    Includes a presence check via GPIO42 ? GPIO18 loopback.

    Relays can be connected to configurable GPIO pins.
    """

    def __init__(self, relay_pins=(13, 14), test_pins=(18, 42)):
        """
        Initialize the SwitchModule:
         1. Verify module presence via GPIO42 ? GPIO18 loopback.
         2. Initialize relay pins as outputs.

        Args:
            relay_pins (tuple): GPIO pins controlling the relays.
        """
        self.relay_pins = relay_pins
        self.test_pins = test_pins
        self.relays = []

        self._check_module_presence()

        for pin in relay_pins:
            try:
                relay = Pin(pin, Pin.OUT)
                relay.value(0)  # start OFF
                self.relays.append(relay)
            except Exception:
                self.relays.append(None)

        if not any(self.relays):
            raise Exception("No relay pins initialized. Please check wiring.")

    def _check_module_presence(self):
        """
        Verifies that the SwitchModule is physically placed on the board.
        """
        test_out = Pin(self.test_pins[0], Pin.OUT)
        test_in = Pin(self.test_pins[1], Pin.IN, Pin.PULL_DOWN)

        test_out.value(1)
        sleep(0.05)

        if test_in.value() != 1:
            raise Exception("SwitchModule not detected on the board (loopback check failed).")

        test_out.value(0)
        sleep(0.01)

    def set_relay(self, index: int, state: bool):
        """
        Sets the state of a relay.

        Args:
            index (int): Relay index (0 or 1).
            state (bool): True = ON, False = OFF.
        """
        if index < 0 or index >= len(self.relays):
            raise ValueError("Invalid relay index")

        relay = self.relays[index]
        if relay:
            relay.value(1 if state else 0)

    def get_relay_state(self, index: int) -> bool:
        """
        Reads the state of a relay.

        Args:
            index (int): Relay index (0 or 1).

        Returns:
            bool: True if ON, False if OFF.
        """
        if index < 0 or index >= len(self.relays):
            raise ValueError("Invalid relay index")

        relay = self.relays[index]
        return bool(relay.value()) if relay else False
