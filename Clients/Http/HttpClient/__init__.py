import urequests
import time
import gc

class HttpClient:
    def request(self, url, method, headers=None, body=None):
        """
        Perform an HTTP request using the urequests library.

        :param url: The URL for the request.
        :param method: The HTTP method to use, e.g., "GET", "POST", etc.
        :param headers: Optional dictionary of HTTP headers.
        :param body: Optional body data to send with the request.
        :return: A dictionary with 'code', 'content', and 'headers' representing the HTTP status code, response content, and headers.
        """

        if headers is None:
            headers = {}

        try:
            response = urequests.request(method, url, data=body, headers=headers)
            code = response.status_code
            body_resp = response.content
            headers_resp = getattr(response, "headers", {})
            response.close()

            # Yield to allow background tasks (like USB servicing) to run
            time.sleep(0)

            # optional but can help with memory fragmentation issues
            gc.collect()

            return {"code": code, "content": body_resp, "headers": headers_resp}
        except Exception as e:
            return {"code": -1, "content": "Error: " + str(e)}
