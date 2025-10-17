import socket

class FtpClient:
    def __init__(self, host, port=21, timeout=10):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.control = None

    def connect(self):
        """Establish control connection and expect 220."""
        try:
            self.control = socket.socket()
            self.control.settimeout(self.timeout)
            self.control.connect((self.host, self.port))
            code, msg = self._get_response()
            if code != 220:
                self.close()
                raise Exception('Failed to connect: ' + str(code) + ' ' + msg)
        except OSError as e:
            raise Exception('Socket error on connect: ' + str(e))

    def login(self, username, password):
        """Authenticate with USER/PASS."""
        self._send_cmd('USER ' + username)
        code, msg = self._get_response()
        if code == 331:
            self._send_cmd('PASS ' + password)
            code, msg = self._get_response()
        if code != 230:
            raise Exception('Login failed: ' + str(code) + ' ' + msg)

    def list_dir(self, path=''):
        """Return list of directory entries."""
        ds = self._enter_passive()
        if path:
            cmd = 'LIST ' + path
        else:
            cmd = 'LIST'
        self._send_cmd(cmd)
        code, msg = self._get_response()
        if code not in (150, 125):
            ds.close()
            raise Exception('LIST failed: ' + str(code) + ' ' + msg)

        data = b''
        while True:
            chunk = ds.recv(512)
            if not chunk:
                break
            data += chunk
        ds.close()
        self._get_response()  # final reply

        text = data.decode('utf-8', 'ignore')
        return [line for line in text.split('\r\n') if line]

    def download_file(self, remote_path, local_path):
        """Download a remote file to local filesystem."""
        ds = self._enter_passive()
        self._send_cmd('RETR ' + remote_path)
        code, msg = self._get_response()
        if code not in (150, 125):
            ds.close()
            raise Exception('RETR failed: ' + str(code) + ' ' + msg)

        try:
            with open(local_path, 'wb') as f:
                while True:
                    chunk = ds.recv(512)
                    if not chunk:
                        break
                    f.write(chunk)
        except OSError as e:
            raise Exception('File write error: ' + str(e))
        finally:
            ds.close()
        self._get_response()

    def upload_file(self, local_path, remote_path):
        """Upload a local file to the remote server."""
        ds = self._enter_passive()
        self._send_cmd('STOR ' + remote_path)
        code, msg = self._get_response()
        if code not in (150, 125):
            ds.close()
            raise Exception('STOR failed: ' + str(code) + ' ' + msg)

        try:
            with open(local_path, 'rb') as f:
                while True:
                    buf = f.read(512)
                    if not buf:
                        break
                    ds.send(buf)
        except OSError as e:
            raise Exception('File read/send error: ' + str(e))
        finally:
            ds.close()
        self._get_response()

    def delete_file(self, remote_path):
        """Delete a file on the remote server."""
        self._send_cmd('DELE ' + remote_path)
        code, msg = self._get_response()
        if code != 250:
            raise Exception('DELE failed: ' + str(code) + ' ' + msg)

    def close(self):
        """Send QUIT and close the control socket."""
        if self.control:
            try:
                self._send_cmd('QUIT')
                self._get_response()
            except Exception:
                pass
            try:
                self.control.close()
            except Exception:
                pass
            finally:
                self.control = None

    def _send_cmd(self, cmd):
        if not self.control:
            raise Exception('Not connected')
        try:
            self.control.send((cmd + '\r\n').encode('utf-8'))
        except OSError as e:
            raise Exception('Failed sending command ' + cmd + ': ' + str(e))

    def _get_response(self):
        """Read one-line reply, parse code and message."""
        resp = b''
        while True:
            chunk = self.control.recv(512)
            if not chunk:
                break
            resp += chunk
            if b'\r\n' in resp:
                break
        try:
            line = resp.decode('utf-8', 'ignore').strip()
            code = int(line[:3])
            msg = line[4:] if len(line) > 4 else ''
        except Exception as e:
            raise Exception('Malformed response: ' + repr(resp) + ' (' + str(e) + ')')
        return code, msg

    def _enter_passive(self):
        """Enter passive mode; parse 227 reply for data socket."""
        self._send_cmd('PASV')
        code, msg = self._get_response()
        if code != 227:
            raise Exception('PASV failed: ' + str(code) + ' ' + msg)

        start = msg.find('(')
        end = msg.find(')', start)
        if start < 0 or end < 0:
            raise Exception('Invalid PASV response: ' + msg)
        parts = msg[start+1:end].split(',')
        if len(parts) != 6:
            raise Exception('Invalid PASV address: ' + str(parts))

        ip = parts[0] + '.' + parts[1] + '.' + parts[2] + '.' + parts[3]
        port = int(parts[4]) * 256 + int(parts[5])

        try:
            data_sock = socket.socket()
            data_sock.settimeout(self.timeout)
            data_sock.connect((ip, port))
            return data_sock
        except OSError as e:
            raise Exception('Data connection failed: ' + str(e))
