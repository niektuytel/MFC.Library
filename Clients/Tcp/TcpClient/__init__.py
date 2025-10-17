import socket

class TcpClient:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self._sock = None

    def connect(self) -> bool:
        addr = socket.getaddrinfo(self.host, self.port)[0][-1]
        self._sock = socket.socket()
        self._sock.connect(addr)

        return True

    def send(self, data: bytes) -> None:
        if not self._sock:
            self.connect()
        
        if not data.endswith(b"\n"):
            data += b"\n"
        
        self._sock.send(data)

    def receive(self, bufsize: int = 1024, timeout: int = 5) -> bytes:
        if not self._sock:
            raise RuntimeError("Socket is not connected")
        self._sock.settimeout(timeout)
        return self._sock.recv(bufsize)

    def close(self) -> None:
        if self._sock:
            self._sock.close()
            self._sock = None
