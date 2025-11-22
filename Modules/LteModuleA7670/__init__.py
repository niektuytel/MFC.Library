# A7670 LTE module - production-ready MicroPython driver
# Target: SIMCom A7670 series on MicroPython boards
# https://www.ktron.in/wp-content/uploads/2023/03/A76XX-Series_AT_Command_Manual_V1.06-4.pdf?srsltid=AfmBOop_tau5nytjp223Kuo3rHxHCyc92LV5yiCx_57tnR_mwT_F5psy
# https://www.cika.com/soporte/Information/GSMmodules/A76xx/A76XX_Series_HTTP(S)_Application_Note_V1.03.pdf

import time
from machine import UART, Pin

class UartReader:
    def __init__(self, uart, bufsize=4096):
        self.uart = uart
        self.buf = bytearray(bufsize)
        self.size = bufsize
        self.head = 0
        self.tail = 0
        self._scratch = bytearray(1024)

    def reset(self):
        self.head = 0
        self.tail = 0
        # drain uart hardware FIFO
        while self.uart.any():
            self.uart.read()

    def _space(self):
        if self.head >= self.tail:
            return self.size - (self.head - self.tail) - 1
        return (self.tail - self.head) - 1

    def available(self):
        if self.head >= self.tail:
            return self.head - self.tail
        return self.size - (self.tail - self.head)

    def _push_from_uart(self):
        n = self.uart.any()
        if not n:
            return 0
        n = min(n, len(self._scratch), self._space())
        if n <= 0:
            return 0
        got = self.uart.readinto(self._scratch, n)
        if not got:
            return 0
        end = min(self.size - self.head, got)
        self.buf[self.head:self.head+end] = self._scratch[:end]
        self.head = (self.head + end) % self.size
        left = got - end
        if left:
            self.buf[self.head:self.head+left] = self._scratch[end:end+left]
            self.head = (self.head + left) % self.size
        return got

    def _find_any(self, tokens):
        # return (pos_from_tail_inclusive, matched_index) or (-1, -1)
        if not tokens:
            return -1, -1
        if any(len(t) == 0 for t in tokens):
            raise ValueError("Tokens must be non-empty")

        n = self.available()
        if n == 0:
            return -1, -1

        t_lens = [len(t) for t in tokens]
        t0 = [t[0] for t in tokens]             # avoid tok[0] on every miss
        states = [0] * len(tokens)
        idx = self.tail

        for i in range(n):
            b = self.buf[idx]
            for k, tok in enumerate(tokens):
                s = states[k]
                if b == tok[s]:
                    s += 1
                    if s == t_lens[k]:
                        return i + 1, k         # consume through match end
                    states[k] = s
                else:
                    states[k] = 1 if b == t0[k] else 0
            idx = (idx + 1) % self.size
        return -1, -1

    def _pop_bytes(self, count):
        out = bytearray(count)
        n = min(self.size - self.tail, count)
        out[0:n] = self.buf[self.tail:self.tail+n]
        self.tail = (self.tail + n) % self.size
        left = count - n
        if left:
            out[n:] = self.buf[self.tail:self.tail+left]
            self.tail = (self.tail + left) % self.size
        return bytes(out)

    def read_until(self, token, timeout_ms):
        return self.read_until_any((token,), timeout_ms)[0]

    def read_until_any(self, tokens, timeout_ms):
        start = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), start) < timeout_ms:
            self._push_from_uart()
            pos, which = self._find_any(tokens)
            if pos >= 0:
                return self._pop_bytes(pos), which
            time.sleep_ms(1)
        # timeout: return what we have (non-fatal)
        have = self.available()
        if have:
            return self._pop_bytes(have), -1
        return b"", -1

    def read_exact(self, length, timeout_ms):
        start = time.ticks_ms()
        out = bytearray(length)
        got = 0
        while got < length and time.ticks_diff(time.ticks_ms(), start) < timeout_ms:
            self._push_from_uart()
            avail = self.available()
            if avail:
                take = min(avail, length - got)
                n = min(self.size - self.tail, take)
                out[got:got+n] = self.buf[self.tail:self.tail+n]
                self.tail = (self.tail + n) % self.size
                got += n
                left = take - n
                if left:
                    out[got:got+left] = self.buf[self.tail:self.tail+left]
                    self.tail = (self.tail + left) % self.size
                    got += left
            else:
                time.sleep_ms(1)
        return bytes(out[:got])

    def read_all_now(self):
        self._push_from_uart()
        have = self.available()
        if not have:
            return b""
        return self._pop_bytes(have)

class LteModuleA7670:
    # Tunables
    DEFAULT_BAUD       = 115200
    READ_CHUNK_MS      = 15
    INTER_CMD_DELAY_MS = 8
    AT_TIMEOUT_MS      = 2000
    OK_TOKEN           = b"\r\nOK\r\n"
    ERR_TOKEN          = b"\r\nERROR\r\n"
    DOWNLOAD_TOKEN     = b"\r\nDOWNLOAD\r\n"
    HTTPACTION_TOKEN   = b"+HTTPACTION: "
    HTTPPOSTFILE_TOKEN = b"+HTTPPOSTFILE: "
    
    # Precompiled byte patterns (no regex)
    _CPIN_RDY  = b"+CPIN: READY"
    _CGACT_1_1 = b"+CGACT: 1,1"
    _CSQ_TAG   = b"+CSQ:"
    _CGPADDR   = b"+CGPADDR: 1,"

    def __init__(self, uart_id=2, baud=DEFAULT_BAUD, tx=17, rx=16, pwrkey_pin=15):
        """
        logger: callable(str) or None. If provided, used for debug logs.
        """
        self._http_inited = False
        self._pdp_active  = False
        self.pwr = Pin(pwrkey_pin, Pin.OUT)  # idle high on many boards
        
        self.uart = UART(uart_id, baudrate=baud, tx=tx, rx=rx)
        self.uart_reader = UartReader(self.uart, bufsize=4096)
        self.uart_reader.reset()
        
        if not self._module_connected():
            raise Exception("LTE module not detected. Plug the module into the board.")

        self._initialize()

    def _module_connected(self):
        """
        Detects whether the module responds on a basic hardware loop.
        Assumes GPIO1 input is looped back to GPIO2 output.
        """
        test_out = Pin(2, Pin.OUT)
        test_in = Pin(1, Pin.IN)
        test_out.value(1)
        time.sleep_ms(50)
        return test_in.value() == 1
    
    def _initialize(self):
        """
        Initialize the LTE module.
        """
        while True:
            self.at("AT", tries=4, timeout_ms=9000)
            self.at("ATE0")  # Disable command echo
            self.at("AT+CMEE=2")  # human-readable errors
    
            # SIM ready
            if self._wait_for_cpin_ready():
                return  # success
    
            print(f"SIM not ready, retrying in 60 seconds... (attempt {attempt + 1})")
            time.sleep(60)
    
    def _restart(self):
        # Assert PWRKEY low for 1–2 seconds
        self.pwr.off()
        time.sleep_ms(1500)

        # Release (drive high again)
        self.pwr.on()

        # Give modem time to boot up
        time.sleep_ms(5000)   # datasheet says ~3–5 s before AT is responsive

    def _uart_write(self, cmd_bytes: bytes):
        self.uart.write(cmd_bytes + b"\r\n")
        time.sleep_ms(self.INTER_CMD_DELAY_MS)

    def _http_para(self, key, value, timeout_ms=5000):
        # Best-effort setter; ignore ERROR so setup keeps going on firmwares
        if isinstance(value, str):
            cmd = 'AT+HTTPPARA="{}","{}"'.format(key, value.replace('\n', '').replace('\r', '').replace('"', '\\"'))
        else:
            cmd = 'AT+HTTPPARA="{}",{}'.format(key, value)
        self.at(cmd, timeout_ms=timeout_ms)

    def _ensure_dns(self, primary="8.8.8.8", secondary="1.1.1.1"):
        # See if the active PDP has DNS
        r = self.at("AT+CGCONTRDP=1", timeout_ms=9000)
        # crude check: no dotted-quad DNS found or zeros present
        if (b"0.0.0.0" in r) or (r.count(b".") < 6):
            self.at(f'AT+CDNSCFG="{primary}","{secondary}"', timeout_ms=5000)

    def _wait_for_cpin_ready(self, timeout_ms=60_000, backoff_ms=500, max_backoff_ms=3000) -> bool:
        """
        Wait for +CPIN: READY, handling 'SIM busy' and unsolicited URCs calmly.
        Returns True when ready, False on timeout.
        """
        t0 = time.ticks_ms()
        delay = backoff_ms

        # quick passive drain of any boot URCs
        _ = self.uart_reader.read_all_now()

        while time.ticks_diff(time.ticks_ms(), t0) < timeout_ms:
            # Ask CPIN; don't freak out if you get CME ERROR / URCs in the mix
            resp = self.at("AT+CPIN?", timeout_ms=9000)

            # Normalize: ignore embedded NULs and compress spaces
            resp = resp.replace(b"\x00", b" ")
            if b"+CPIN: READY" in resp:
                return True

            # Typical transient: "+CME ERROR: SIM busy"
            if b"SIM busy" in resp or b"+CME ERROR" in resp:
                time.sleep_ms(delay)
                delay = min(int(delay*1.5), max_backoff_ms)
                continue

            # We often see unsolicited URCs arrive in the same read:
            # *ATREADY: 1, +CPIN: READY (without OK), etc.
            # Check ring buffer again briefly to catch them.
            extra = self.uart_reader.read_all_now()
            extra = extra.replace(b"\x00", b" ")
            if b"+CPIN: READY" in extra:
                return True

            time.sleep_ms(delay)
            delay = min(int(delay*1.5), max_backoff_ms)

        return False

    def _wait_for_registration(self, timeout_ms=120_000, poll_interval_ms=2000):
        start = time.ticks_ms()
        next_poll = 0
        while time.ticks_diff(time.ticks_ms(), start) < timeout_ms:
            # poll
            if time.ticks_diff(time.ticks_ms(), next_poll) >= 0:
                resp = self.at("AT+CEREG?", timeout_ms=1500)
                if b",1" in resp or b",5" in resp:
                    print(f"[LTE] Registered: {resp!r}")
                    return True
                
                # Special case: 0,0 (not searching) ? keep waiting; CFUN/PLMN fixes are higher-level
                print(f"[LTE] Not registered yet: {resp!r}")
                next_poll = time.ticks_add(time.ticks_ms(), poll_interval_ms)
            time.sleep_ms(200)

        print(f"[LTE] Registration timed out after {timeout_ms} ms")
        return False
    
    def at(self, cmd: str | bytes, tries=1, poll_ms=0, timeout_ms: int = AT_TIMEOUT_MS, success_token: bytes = OK_TOKEN, enable_debug_logging:bool = False) -> bytes:
        """Send AT command and return raw response bytes (no logging noise)."""
        resp = b""
        for _ in range(tries):
            payload = cmd.encode() if isinstance(cmd, str) else cmd
            self._uart_write(payload)

            r, _which = self.uart_reader.read_until_any((success_token, self.ERR_TOKEN, b"+CME ERROR"), timeout_ms)
            resp = r
            
            if enable_debug_logging:
                if len(resp) < 200:
                    print(f"[AT] {payload!r} -> {resp!r}")
                else:
                    preview = resp[:100] + b"..."
                    print(f"[AT] {payload!r} -> {preview!r}")

                if success_token in resp or _which != -1:
                    return resp

            time.sleep_ms(poll_ms)
        return resp

    def http_setup(self, apn: str = "internet", cid: int = 1, cold_boot=False) -> bool:
        # Only do a baseband reboot on cold recovery
        if cold_boot:
            self.at('AT+CFUN=0')
            self.at('AT+CNMP=38')  # or keep your preferred RAT policy
            self.at('AT+CFUN=1,1')
            if not self._wait_for_cpin_ready(20000):
                raise Exception("SIM not ready after CFUN")

        # Ensure registered; avoid forcing COPS unless needed
        r = self.at("AT+CEREG?", timeout_ms=1500)
        if b",1" not in r and b",5" not in r:
            # only if not auto:
            cops = self.at("AT+COPS?", timeout_ms=1500)
            if b"+COPS: 1," in cops or b"+COPS: 2," in cops:
                self.at("AT+COPS=0")
            if not self._wait_for_registration(120_000):
                raise Exception("Network not registered")
            # PDP: define once, activate only if not active
            if apn:
                self.at(f'AT+CGDCONT={cid},"IP","{apn}"', timeout_ms=5000)

            cg = self.at("AT+CGACT?", timeout_ms=3000)
            if b"+CGACT: 1,1" not in cg:
                self.at(f"AT+CGACT=1,{cid}", timeout_ms=30000)
            self._pdp_active = True

            self._ensure_dns()
            
        # HTTP/TLS: initialize only once
        if not self._http_inited:
            if self.OK_TOKEN not in self.at("AT+HTTPINIT", timeout_ms=2000):
                self.at("AT+HTTPTERM", timeout_ms=1000)
                time.sleep_ms(100)
                self.at("AT+HTTPINIT", timeout_ms=9000)

            # One-time defaults
            self._http_para("READMODE", 1)
            self._http_para("RECVTO", 60)       # you had 90; lower if you want
            self._http_para("CONNECTTO", 60)

            # TLS once
            self.at('AT+CSSLCFG="sslversion",1,3')
            self.at('AT+CSSLCFG="authmode",1,0')
            self.at('AT+CSSLCFG="ignorecertCN",1,0')
            self.at('AT+CSSLCFG="enableSNI",1,1')

            # time sync only once
            self.at("AT+CTZU=1")

            self._http_inited = True

        return True
