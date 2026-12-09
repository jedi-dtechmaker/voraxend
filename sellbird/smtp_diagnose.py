"""Check mail-server network access without authentication or sending mail."""

import errno
import socket


def _resolve(host):
    if not host:
        return None, "host not configured"
    try:
        addresses = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return None, "DNS lookup failed"
    except OSError:
        return None, "DNS lookup failed (network error)"
    if not addresses:
        return None, "DNS returned no addresses"
    return addresses, None


def _connect(addresses, port, timeout=5):
    """Try up to four resolved addresses, with a timeout on each connection."""
    errors = []
    seen = set()
    for family, socktype, proto, _, sockaddr in addresses:
        target = (sockaddr[0], port, *sockaddr[2:])
        if (family, target) in seen:
            continue
        seen.add((family, target))
        try:
            with socket.socket(family, socktype, proto) as conn:
                conn.settimeout(timeout)
                conn.connect(target)
            return "reachable"
        except (socket.timeout, TimeoutError):
            errors.append("connection timed out")
        except OSError as exc:
            errors.append("connection refused" if exc.errno == errno.ECONNREFUSED
                          else "network error")
        if len(seen) >= 4:
            break
    if "connection timed out" in errors:
        return "connection timed out"
    if "connection refused" in errors:
        return "connection refused"
    return "network error"


def diagnose(env):
    """Report DNS and TCP status; return whether configured ports are reachable."""
    results = []
    for name, host, port in (("SMTP", env.smtp_host, env.smtp_port),
                             ("IMAP", env.imap_host or env.smtp_host, env.imap_port)):
        addresses, error = _resolve(host)
        print(f"  {name} DNS: {error or 'resolved'}")
        ports = [port]
        if name == "SMTP" and port in (465, 587):
            ports.append(465 if port == 587 else 587)
        for candidate in ports:
            status = _connect(addresses, candidate) if addresses else "not checked"
            suffix = " (configured)" if candidate == port else " (alternative)"
            print(f"  {name} TCP {candidate}{suffix}: {status}")
            if candidate == port:
                results.append(status == "reachable")
    print("\n  No login was attempted and no email was sent.")
    print("  TCP reachability does not verify TLS settings or login.\n")
    return all(results)
