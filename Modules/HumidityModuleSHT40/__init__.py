from time import sleep
from machine import Pin, SoftI2C

class HumidityModuleSHT40:
    """
    Driver for up to two SHT40 humidity/temperature sensors on separate SoftI2C buses,
    with a check for the module being placed on the board (GPIO1 ? GPIO3 loopback).

    Sensors can be connected on these GPIO pairs (SDA, SCL):
        - (38, 39)
        - (40, 41)
    """

    _SENSOR_PIN_PAIRS = [
        (38, 39),
        (40, 41),
    ]

    # SHT40 single-shot, high repeatability, no clock stretching
    _CMD_SINGLE_HIGH_NO_CS = b'\xFD'

    def __init__(self, allowed_addresses=(0x44, 0x45, 0x46)):
        """
        Initialize:
         1) Verify module presence via GPIO1 ? GPIO3 loopback.
         2) Initialize a SoftI2C instance for each sensor pair.
         3) Probe each bus for an allowed SHT40 address and keep those that return valid data.
        """
        self.allowed_addresses = tuple(allowed_addresses)
        self.active_i2cs = []
        self.active_addresses = []

        self._check_module_presence()

        for sda_pin, scl_pin in self._SENSOR_PIN_PAIRS:
            try:
                i2c_bus = SoftI2C(scl=Pin(scl_pin), sda=Pin(sda_pin), freq=100_000)
                seen = set(i2c_bus.scan())
                candidate = next((a for a in self.allowed_addresses if a in seen), None)
                if candidate is None:
                    continue

                # Trial read to ensure it behaves like SHT40
                if self._probe_measure(i2c_bus, candidate) is not None:
                    self.active_i2cs.append(i2c_bus)
                    self.active_addresses.append(candidate)

                if len(self.active_i2cs) >= 2:
                    break
            except Exception:
                # Ignore this bus if any error occurs and continue to next
                continue

        if not self.active_i2cs:
            raise Exception("No HumidityModuleSHT40 sensor detected. Check wiring.")
    
    def _check_module_presence(self):
        """
        Verifies that the DistanceModule is physically placed on the board.
        Uses GPIO1 as output and checks GPIO3 for loopback.
        """
        test_out = Pin(8, Pin.OUT)
        test_in = Pin(1, Pin.IN)

        test_out.value(1)
        sleep(0.05)

        if test_in.value() != 1:
            raise Exception("To use the HumidityModuleSHT40, a humidity module must be placed on the board.")

        test_out.value(0)
        sleep(0.01)

    @staticmethod
    def _crc8(data_bytes):
        """CRC-8 with polynomial 0x31 and init 0xFF (Sensirion)."""
        crc = 0xFF
        for b in data_bytes:
            crc ^= b
            for _ in range(8):
                crc = ((crc << 1) ^ 0x31) & 0xFF if (crc & 0x80) else ((crc << 1) & 0xFF)
        return crc

    def _probe_measure(self, i2c_bus: SoftI2C, addr: int):
        """
        Trigger a high-repeatability measurement and return (temp_c, rh_pct),
        or None if CRC fails / transfer errors occur.
        """
        try:
            i2c_bus.writeto(addr, self._CMD_SINGLE_HIGH_NO_CS)
            sleep(0.011)  # ~10 ms typical
            raw = i2c_bus.readfrom(addr, 6)
            if len(raw) != 6:
                return None

            # [T_MSB, T_LSB, T_CRC, RH_MSB, RH_LSB, RH_CRC]
            if (self._crc8(raw[0:2]) != raw[2]) or (self._crc8(raw[3:5]) != raw[5]):
                return None

            t_raw  = (raw[0] << 8) | raw[1]
            rh_raw = (raw[3] << 8) | raw[4]

            temp_c = -45.0 + (175.0 * t_raw / 65535.0)
            rh_pct =  -6.0 + (125.0 * rh_raw / 65535.0)
            if rh_pct < 0.0:   rh_pct = 0.0
            if rh_pct > 100.0: rh_pct = 100.0

            return (temp_c, rh_pct)
        except Exception:
            return None

    # ---- Public API ----
    def read_environment(self):
        """
        Returns:
            List[ (float, float) | None ]:
            one entry per active sensor; None for a failed reading on that bus.
        """
        results = []
        for i2c_bus, addr in zip(self.active_i2cs, self.active_addresses):
            results.append(self._probe_measure(i2c_bus, addr))
        return results
