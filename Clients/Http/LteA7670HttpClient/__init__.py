import time
import LteModuleA7670

class LteA7670HttpClient:
    """
    Production-ready HTTP/HTTPS client over LTE (AT-command based).
    Designed for MicroPython + SIMCom A7670.
    """

    METHOD_MAP = {
        'GET':    0,
        'POST':   1,
        'HEAD':   2,
        'DELETE': 3,
        'PUT':    4,
    }

    TRANSIENT_MODEM_ERR = {703, 706, 707, 714, 718}

    HTTP_CTL_MAX_MS = 120_000
    
    def __init__(self, lte_module: LteModuleA7670|None = None, apn="internet", skip_bringup=False, sslctx_id: int = 1):
        """
        lte_module: LteModuleA7670 or compatible:
          - at(cmd:str, timeout_ms:int)->bytes
          - expect_ok(cmd_bytes:bytes, timeout_ms:int=...)
          - _send_raw(cmd_bytes:bytes)
          - _read_until(token:bytes, timeout_ms:int)->bytes
          - uart.write(bytes)
          - attributes: OK_TOKEN, ERR_TOKEN, log (optional)
        sslctx_id: SSL context to use when URL is HTTPS. We configure it on first use.
        """
        self.lte = LteModuleA7670() if lte_module is None else lte_module
        
        # first time, no RF reboot:
        self.lte.http_setup(apn=apn, cid=1, cold_boot=True)

        self._ssl_ctx_id = int(sslctx_id) if isinstance(sslctx_id, int) else 1
        self._ssl_ctx_ready = False  # configured lazily on first HTTPS URL
    
    def _set_headers(self, headers: dict | None):
        def _q(s): 
            return s.replace("\r", "").replace("\n", "")
    
        for k, v in headers.items():
            line = "%s: %s" % (k, _q(str(v)))
            self.lte._http_para("USERDATA", line)
    
    def _set_content(self, content_type: str, payload: bytes):
        '''
        Set up HTTP POST/PUT content.
        1) Set content type and length
        2) Send AT+HTTPDATA and wait for DOWNLOAD prompt
        3) Send bytes and wait for final OK
        '''
        if not payload:
            return

        self.lte._http_para("ACCEPT", "*/*")
        self.lte._http_para("CONTENT", content_type)
        
        timeout_ms = 60000
        resp = self.lte.at(
            f"AT+HTTPDATA={len(payload)},{timeout_ms}",
            timeout_ms=timeout_ms,
            success_token=self.lte.DOWNLOAD_TOKEN,
        )

        if self.lte.DOWNLOAD_TOKEN not in resp:
            raise RuntimeError("HTTPDATA: DOWNLOAD not received")

        _ = self.lte.at(payload, timeout_ms=timeout_ms, tries=1)

    def _set_post_action(self, file_name: str, method: str) -> tuple[int, int]:
        self.lte._uart_write(f'AT+HTTPPOSTFILE="{file_name}",1,{self.METHOD_MAP[method]},1'.encode())
        
        # Wait until the URC appears using the shared ring buffer
        r, which = self.lte.uart_reader.read_until_any(
            (self.lte.HTTPPOSTFILE_TOKEN, self.lte.ERR_TOKEN, b"+CME ERROR"),
            self.HTTP_CTL_MAX_MS,
        )

        if which != 0:
            raise ValueError("Invalid HTTP response (no +HTTPPOSTFILE)")

        line = self.lte.uart_reader.read_until(b"\r\n", 2000)
        parts = line.strip().split(b",")
        try:
            total_len = int(parts[0])
            status = int(parts[1])
        except: # unknown
            total_len = 10000
            status = -1

        return status, total_len

    def _set_action(self, method: str) -> tuple[int, int]:
        self.lte._uart_write(f'AT+HTTPACTION={self.METHOD_MAP[method]}'.encode())

        # Wait until the URC appears using the shared ring buffer
        _, which = self.lte.uart_reader.read_until_any(
            (self.lte.HTTPACTION_TOKEN, self.lte.ERR_TOKEN, b"+CME ERROR"),
            self.HTTP_CTL_MAX_MS,
        )
        if which != 0:  # not HTTPACTION
            raise ValueError("Invalid HTTP response (no +HTTPACTION)")

        # Read the numbers line that follows the token
        line = self.lte.uart_reader.read_until(b"\r\n", 2000)
        parts = line.strip().split(b",")
        if len(parts) != 3:
            raise ValueError("Malformed +HTTPACTION line: %r" % line)
        status = int(parts[1])
        total_len = int(parts[2])
        return status, total_len
    
    def _send(self, method: str, url: str, headers: dict | None, payload: bytes, content_type: str | None) -> tuple[int, int]:
        self.lte._http_para("URL", url)

        if payload is None or len(payload) <= 512:
            if headers:
                self._set_headers(headers)
            
            if method in ("POST", "PUT") and payload is not None:
                self._set_content(content_type, payload)
        
            status, content_length = self._set_action(method)
            return status, content_length

        filename = "t1.txt"
        payload_length = len(payload)
        
        self.lte.at(b'AT+FSCD=c:/')
        self.lte.at(f'AT+FSDEL={filename}')# delete if exists
        self.lte.at(f'AT+CFTRANRX="c:/{filename}",{payload_length}', success_token=b'\r\n>\r\n', timeout_ms=15000)
        self.lte.at(payload)

        status, content_length = self._set_post_action(filename, method)
        return status, content_length

    def _get_headers(self) -> dict:
        """
        Convert HTTPHEAD response to a header dict (case-preserving keys).
        Decode using ISO-8859-1 per RFC 7230 compatibility.
        """
        resp = self.lte.at("AT+HTTPHEAD", timeout_ms=120_000)
        if self.lte.OK_TOKEN not in resp:
            return {}
        
        headers = {}
        text = resp.decode()
        lines = text.strip().split("\r\n")
        for line in lines:
            if ": " in line:
                k, v = line.split(": ", 1)
                headers[k.strip()] = v.strip()
        return headers
    
    def _http_total_len(self, timeout_ms=30000) -> int:
        q = self.lte.at("AT+HTTPREAD?", timeout_ms=timeout_ms)
        if self.lte.OK_TOKEN not in q:
            return -1

        i = q.find(b"+HTTPREAD: LEN,")
        if i < 0:
            return -1
        try:
            return int(q[i:].split(b",", 1)[1].split(b"\r\n", 1)[0])
        except:
            return -1

    def _http_read_chunk(self, start_offset: int, byte_size: int, timeout_ms: int = 30000) -> bytes:
        _ = self.lte.at(f"AT+HTTPREAD={start_offset},{byte_size}", timeout_ms=timeout_ms, tries=1) # b'AT+HTTPREAD=70656,1024\r\r\nOK\r\n'
        
        content = self.lte.uart_reader.read_until(b"+HTTPREAD: 0\r\n", timeout_ms)
        start = len(f"\r\n+HTTPREAD: {byte_size}\r\n")# b'\r\n+HTTPREAD: 1024\r\n'
        return content[start:(start + byte_size)]
    
    def _get_body(self, method: str, content_length: int, chunk_size: int, timeout_ms: int, enable_debug_logging:bool = False) -> bytes:
        if method == "HEAD" or content_length == 0:
            return b""

        total = self._http_total_len(timeout_ms)
        if total == -1:
            return b""
        elif total <= 0 and content_length > 0:
            total = content_length

        off = 0
        out = bytearray()
        CHUNK = 1024

        while off < total or (total == 0 and off == 0):
            n = CHUNK if total == 0 else min(CHUNK, total - off)
            part = self._http_read_chunk(off, n, timeout_ms)

            if not part:
                break
            out += part
            off += len(part)

            # If total unknown (total==0), keep reading until a zero-length frame
            if total == 0 and len(part) < n:
                break

        if enable_debug_logging:
            print(f"[HTTP] Received {len(out)} bytes, expected {total} bytes")
        
        return bytes(out)

    def request(self, url, method, headers=None, body: str | bytes | None = None,
                timeout=60000, content_type="application/json", chunk_size=1024,
                retries: int = 0, reset_on_fail: bool = True, enable_debug_logging:bool = False):
        """
        Send an HTTP request via LTE module.
        retries: number of retry attempts if the request fails.
        reset_on_fail: if True, will try http_setup() or full reset between retries.
        """
        payload = body.encode() if isinstance(body, str) else body
        last_exc = None
        for attempt in range(max(1, retries)):  # always at least once
            try:
                method = method.upper()
                if method not in self.METHOD_MAP:
                    raise ValueError("Unsupported HTTP method: %s" % method)

                status, content_length = self._send(method, url, headers, payload, content_type)

                if status in self.TRANSIENT_MODEM_ERR or status >= 700:
                    raise RuntimeError(f"Transient modem error: {status}")

                resp_headers = self._get_headers()
                resp_body = self._get_body(method, content_length, chunk_size, timeout)

                return {"code": status, "content": resp_body, "headers": resp_headers}

            except Exception as e:
                last_exc = e
                print(f"[WARN] Request attempt {attempt+1}/{retries+1} failed: {e}")
                if attempt < retries:
                    if reset_on_fail:
                        try:
                            self.lte.http_setup()
                        except Exception as inner:
                            print(f"[WARN] http_setup recovery failed: {inner}")
                    time.sleep_ms(1000 * (attempt + 1))  # backoff
                    continue
                else:
                    break

        return {"code": -1, "content": f"Error after {retries+1} attempts: {last_exc}"}
  
