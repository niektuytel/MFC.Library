from time import sleep
from machine import Pin, SoftI2C

class DistanceModule10120:
    """
    Driver for up to four TOF10120 distance sensors on separate SoftI2C buses,
    with a check for the module being placed on the board (GPIO1?GPIO2 loopback).

    Sensors can be connected on these GPIO pairs (SDA, SCL):
        - (4, 5)
        - (6, 7)
        - (9, 10)
        - (11, 12)
    """

    _SENSOR_PIN_PAIRS = [
        (4, 5),
        (6, 7),
        (9, 10),
        (11, 12),
    ]

    def __init__(self, tof_address: int = 0x52):
        """
        Initialize the DistanceModule:
         1. Verify module presence via GPIO21?GPIO47 loopback.
         2. Initialize a SoftI2C instance for each sensor pair.
         3. Probe each bus; keep only those responding with valid distance.

        Args:
            tof_address (int): 7-bit I2C address of the TOF10120 sensor.
        """
        self.tof_address = tof_address
        self.active_i2cs = []

        self._check_module_presence()

        for sda_pin, scl_pin in self._SENSOR_PIN_PAIRS:
            try:
                i2c_bus = SoftI2C(scl=Pin(scl_pin), sda=Pin(sda_pin), freq=100_000)

                raw = self._probe_distance(i2c_bus)
                if raw is not None:
                    self.active_i2cs.append(i2c_bus)
            except Exception as e:
                continue

        self._check_sensor_connection()

    def _check_module_presence(self):
        """
        Verifies that the DistanceModule is physically placed on the board.
        Uses GPIO1 as output and checks GPIO2 for loopback.
        """
        test_out = Pin(21, Pin.OUT)
        test_in = Pin(47, Pin.IN)

        test_out.value(1)
        sleep(0.05)

        if test_in.value() != 1:
            raise Exception("To use the DistanceModule, a depth-sensor module must be placed on the board.")

        test_out.value(0)
        sleep(0.01)

    def _probe_distance(self, i2c_bus: SoftI2C) -> int | None:
        """
        Sends a measurement request and reads the result.

        Args:
            i2c_bus: The I2C bus to use for communication.

        Returns:
            int: Distance in mm if valid, or None if zero.
        """
        i2c_bus.writeto(self.tof_address, b'\x00')
        sleep(0.01)

        data = i2c_bus.readfrom(self.tof_address, 2)
        distance = (data[0] << 8) | data[1]

        return distance if distance != 0 else None

    def _check_sensor_connection(self):
        if not self.active_i2cs:
            raise Exception("No distance sensor detected. Please check your wiring and connections.")

    def read_distance(self) -> list[int | None]:
        """
        Reads distances from all active sensors.

        Returns:
            List of distance measurements (in mm) or None for failed readings.
        """
        results = []
        for i2c in self.active_i2cs:
            try:
                results.append(self._probe_distance(i2c))
            except Exception:
                results.append(None)
        return results
