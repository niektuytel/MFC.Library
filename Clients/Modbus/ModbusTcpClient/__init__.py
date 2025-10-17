import socket
import struct

class ModbusTcpClient:
    """
    Simple Modbus TCP client for MicroPython (ESP32).
    Supports reading/writing holding and input registers.
    """
    def __init__(self, settings):
        self.host = settings.get("host")
        self.port = settings.get("port", 502)
        self.timeout = settings.get("timeout", 3)
        self.unit_id = settings.get("unit_identifier", 1)
        self.transaction_id = 0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)

        try:
            self.sock.connect((self.host, self.port))
        except OSError as e:
            raise Exception(f"Could not reach Modbus server at {self.host}:{self.port}: {e}")

    def close(self):
        if self.sock:
            self.sock.close()
            self.sock = None

    def _recv_exact(self, nbytes):
        """Receive exactly nbytes or raise error."""
        data = b""
        while len(data) < nbytes:
            chunk = self.sock.recv(nbytes - len(data))
            if not chunk:
                raise Exception("Socket closed during receive")
            data += chunk
        return data

    def _build_request(self, func, addr, count, values=None):
        """Build MBAP header and PDU for Modbus requests."""
        self.transaction_id = (self.transaction_id + 1) & 0xFFFF
        proto_id = 0
        if func in (3, 4, 6):
            length = 6
            header = struct.pack(">HHHB", self.transaction_id, proto_id, length, self.unit_id)
            body = struct.pack(">BHH", func, addr, count)
        elif func == 16:
            byte_count = count * 2
            length = 7 + byte_count
            header = struct.pack(">HHHB", self.transaction_id, proto_id, length, self.unit_id)
            body = struct.pack(">BHHB", func, addr, count, byte_count)
            for v in values or []:
                body += struct.pack(">H", v)
        else:
            raise Exception(f"Unsupported function code: {func}")
        return header + body

    def _send_request(self, request):
        """Send request and return full response."""
        self.sock.sendall(request)
        mbap = self._recv_exact(7)
        _, _, length, _ = struct.unpack(">HHHB", mbap)
        pdu = self._recv_exact(length - 1)
        return mbap + pdu

    def _check_exception(self, resp, expected):
        """Raise on Modbus exception or unexpected code."""
        code = resp[7]
        if code == expected:
            return
        if code & 0x80:
            exc_code = resp[8] if len(resp) > 8 else None
            raise Exception(f"Modbus exception {hex(code)} code {exc_code}")
        raise Exception(f"Unexpected function code: {code}")

    def read_holding_registers(self, addr, count):
        resp = self._send_request(self._build_request(3, addr, count))
        self._check_exception(resp, 3)
        return [struct.unpack(">H", resp[9 + 2*i:11 + 2*i])[0] for i in range(count)]

    def read_input_registers(self, addr, count):
        resp = self._send_request(self._build_request(4, addr, count))
        self._check_exception(resp, 4)
        return [struct.unpack(">H", resp[9 + 2*i:11 + 2*i])[0] for i in range(count)]

    def write_register(self, addr, value):
        resp = self._send_request(self._build_request(6, addr, value))
        self._check_exception(resp, 6)
        return True

    def write_registers(self, addr, values):
        resp = self._send_request(self._build_request(16, addr, len(values), values))
        self._check_exception(resp, 16)
        return True
