from machine import Pin
from neopixel import NeoPixel

class LedClient:
    def __init__(self, pin_num=48):
        self.np = NeoPixel(Pin(pin_num, Pin.OUT), 1)
        self.show((0,0,0))

    def show(self, color):
        """Set the NeoPixel to the given color."""
        self.np[0] = color
        self.np.write()
