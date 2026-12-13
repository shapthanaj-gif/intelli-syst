from urllib.parse import urlsplit, urldefrag


class NetworkDataCapture:

    def __init__(self, max_records=10):
        self.max_records = max(0, min(max_records, 20))
        self.records = []
        self.seen = set()

    def observe(self, response):
        if len(self.records) >= self.max_records:
            return

        try:
            request = response.request

            if request.method != "GET":
                return

            if request.resource_type not in ("xhr", "fetch"):
                return

            if request.redirected_from is not None:
                return

            if not 200 <= response.status < 300:
                return

            content_type = response.headers.get(
                "content-type", ""
            ).lower().split(";")[0].strip()

            if not (
                content_type == "application/json"
                or content_type.endswith("+json")
            ):
                return

            url = urldefrag(response.url)[0]
            parsed = urlsplit(url)

            if parsed.scheme not in ("http", "https"):
                return

            if not parsed.hostname:
                return

            if parsed.username or parsed.password:
                return

            # Do not retain credential-bearing requests.
            headers = request.headers

            if any(
                key.lower() in (
                    "authorization", "cookie",
                    "proxy-authorization", "x-api-key"
                )
                for key in headers
            ):
                return

            # Initially exclude query-bearing URLs to avoid
            # retaining tokens or session identifiers.
            if parsed.query:
                return

            if url in self.seen:
                return

            self.seen.add(url)

            self.records.append({
                "url": url,
                "kind": "network_json",
                "content_type": content_type,
                "http_status": response.status,
                "discovery_method": "playwright_response",
                "status": "discovered_not_acquired",
                "verification_status": "unverified"
            })

        except (ValueError, AttributeError, TypeError):
            return
