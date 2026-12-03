"""Verify a new HTTPS request and its route through the running production core."""

import http.client
import ssl
import time
from contextlib import closing

from panel.runtime import controller


HOST = "www.gstatic.com"
PATH = "/generate_204"
TIMEOUT = 10


def verify(node_name, secret):
    deadline = time.monotonic() + TIMEOUT

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError
        return seconds

    stage = "unconfirmed"
    try:
        mixed = controller("/configs", timeout=min(3, remaining()), secret=secret).get("mixed-port")
        if type(mixed) is not int or not 0 < mixed <= 65535:
            return "proxy"
        stage = "proxy"
        with closing(http.client.HTTPSConnection("127.0.0.1", mixed, timeout=remaining())) as connection:
            connection.set_tunnel(HOST, 443)
            connection.connect()
            # Keep this authenticated TLS tunnel open while observing Mihomo's actual route.
            address, port = connection.sock.getsockname()
            stage = "unconfirmed"
            snapshot = controller("/connections", timeout=min(3, remaining()), secret=secret)
            route_error = "unconfirmed"
            for row in snapshot.get("connections") or []:
                meta = row.get("metadata") or {}
                if (meta.get("sourceIP") == address and str(meta.get("sourcePort")) == str(port)
                        and str(meta.get("inboundPort")) == str(mixed) and meta.get("host") == HOST
                        and str(meta.get("destinationPort")) == "443" and meta.get("network") == "tcp"):
                    if row.get("chains"):
                        route_error = None if row["chains"][0] == node_name else "route"
                    break

            stage = "http"
            connection.sock.settimeout(remaining())
            connection.request("GET", PATH, headers={"Host": HOST, "Connection": "close",
                                                     "Cache-Control": "no-cache"})
            with connection.getresponse() as response:
                return route_error if response.status == 204 else "http"
    except TimeoutError:
        return "timeout"
    except ssl.SSLError:
        return "tls"
    except (OSError, http.client.HTTPException, ValueError, TypeError, AttributeError):
        # The UI only receives stable categories, never controller output or upstream details.
        return stage
