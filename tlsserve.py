"""The secure (https) door next to the normal one (v3.4; 3.0 Nov: trusted certificates for fingerprint / face).

Phones only allow the camera, and every browser only allows fingerprint / face sign-in, on a secure address.
The app serves the same pages on https://<name>:5443 (TOPS_HTTPS_PORT) with one of two certificates:

A. LOCAL NAME (free): the app makes its own small certificate authority, "TOPS Result Local CA"
   (DATA_DIR/tls/ca.pem), and with it a certificate for this PC's names and addresses and the local name the
   Admin chose (for example tops-result.local). Each phone / PC installs ca.crt ONCE (page /trust); after that
   the address is trusted with no warning.
B. REAL DOMAIN: the Admin uploads the certificate of the department's own domain (for example
   results.toposaki.edu.ng). When a browser asks for that name, that certificate is used; nothing to install.

Both work at the same time: the browser says which name it wants and the matching certificate is given."""
import datetime
import ipaddress
import os
import socket
import ssl
import threading

HTTPS_PORT = int(os.environ.get("TOPS_HTTPS_PORT", "5443"))
STATE = {"running": False, "port": HTTPS_PORT, "error": "", "data_dir": ""}
_CTX = {}


def local_ips():
    ips = {"127.0.0.1"}
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            ips.add(ip)
    except OSError:
        pass
    return sorted(i for i in ips if ":" not in i)


def primary_ip():
    """The number this PC has on the WiFi / LAN now (the one other devices use), or ''."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return "" if ip.startswith("127.") else ip
    except OSError:
        ips = [i for i in local_ips() if not i.startswith("127.")]
        return ips[0] if ips else ""


def sslip_name(ip):
    """172.23.20.26 -> 172-23-20-26.sslip.io (a free public name that points back to that number)."""
    return f"{ip.replace('.', '-')}.sslip.io" if ip else ""


def pc_name():
    return (socket.gethostname() or "localhost").split(".")[0].lower()


def default_local_name():
    return f"{pc_name()}.local"


def folder(data_dir):
    f = os.path.join(data_dir, "tls")
    os.makedirs(f, exist_ok=True)
    return f


def _key_pem(k):
    from cryptography.hazmat.primitives import serialization
    return k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                           serialization.NoEncryption())


def ensure_ca(data_dir):
    """The app's own certificate authority (made once, 20 years) -> (ca_cert, ca_key) objects."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    f = folder(data_dir)
    cp, kp = os.path.join(f, "ca.pem"), os.path.join(f, "ca-key.pem")
    if os.path.exists(cp) and os.path.exists(kp):
        with open(cp, "rb") as a, open(kp, "rb") as b:
            return x509.load_pem_x509_certificate(a.read()), serialization.load_pem_private_key(b.read(), None)
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"TOPS Result Local CA ({pc_name()})"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "TOPS Civil Engineering")])
    now = datetime.datetime.now(datetime.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
         .not_valid_after(now + datetime.timedelta(days=7300))
         .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
         .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                      content_commitment=False, key_encipherment=False, data_encipherment=False,
                                      key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
         .add_extension(x509.SubjectKeyIdentifier.from_public_key(k.public_key()), critical=False)
         .sign(k, hashes.SHA256()))
    with open(kp, "wb") as fh:
        fh.write(_key_pem(k))
    with open(cp, "wb") as fh:
        fh.write(c.public_bytes(serialization.Encoding.PEM))
    return c, k


def ca_der(data_dir):
    """ca.crt as the phones like it (DER)."""
    from cryptography.hazmat.primitives import serialization
    return ensure_ca(data_dir)[0].public_bytes(serialization.Encoding.DER)


def ensure_cert(data_dir, local_name=None):
    """The local certificate (signed by the app's CA) for this PC's names, addresses and the local name."""
    f = folder(data_dir)
    cert, key = os.path.join(f, "cert.pem"), os.path.join(f, "key.pem")
    names = sorted({"localhost", pc_name(), default_local_name(), (local_name or "").strip().lower()} - {""})
    ips = local_ips()
    stamp = os.path.join(f, "names.txt")
    want = " ".join(names + ips)
    old = open(stamp).read().split() if os.path.exists(stamp) else []
    if os.path.exists(cert) and os.path.exists(key) and set(want.split()) <= set(old) and \
            os.path.exists(os.path.join(f, "ca.pem")):
        return cert, key
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    ca, ca_key = ensure_ca(data_dir)
    keep = sorted(set(want.split()) | set(old))              # an address used before keeps working
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    alt = []
    for n in keep:
        try:
            alt.append(x509.IPAddress(ipaddress.ip_address(n)))
        except ValueError:
            alt.append(x509.DNSName(n))
    now = datetime.datetime.now(datetime.timezone.utc)
    c = (x509.CertificateBuilder()
         .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, (local_name or default_local_name())[:60])]))
         .issuer_name(ca.subject).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
         .not_valid_after(now + datetime.timedelta(days=397))   # phones refuse longer than ~13 months
         .add_extension(x509.SubjectAlternativeName(alt), critical=False)
         .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
         .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
         .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
         .sign(ca_key, hashes.SHA256()))
    with open(key, "wb") as fh:
        fh.write(_key_pem(k))
    with open(cert, "wb") as fh:                              # the certificate, then the CA (full chain)
        fh.write(c.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(serialization.Encoding.PEM))
    with open(stamp, "w") as fh:
        fh.write(" ".join(keep))
    return cert, key


def cert_expiry(path):
    from cryptography import x509
    with open(path, "rb") as fh:
        c = x509.load_pem_x509_certificate(fh.read())
    try:
        return c.not_valid_after_utc
    except AttributeError:                                    # older cryptography
        return c.not_valid_after.replace(tzinfo=datetime.timezone.utc)


def cert_names(path):
    from cryptography import x509
    with open(path, "rb") as fh:
        c = x509.load_pem_x509_certificate(fh.read())
    try:
        return [str(n) for n in c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
                .get_values_for_type(x509.DNSName)]
    except x509.ExtensionNotFound:
        return []


def name_matches(host, names):
    host = (host or "").lower()
    for n in names:
        n = n.lower()
        if n == host or (n.startswith("*.") and host.endswith(n[1:]) and host.count(".") == n.count(".")):
            return True
    return False


def save_domain_cert(data_dir, cert_bytes, key_bytes=None, pfx_password=""):
    """Check and keep the real domain's certificate (PEM certificate + key, or one .pfx / .p12) -> its names."""
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12
    if key_bytes is None:                                     # a .pfx / .p12 file
        key, cert, extra = pkcs12.load_key_and_certificates(cert_bytes, (pfx_password or "").encode() or None)
        if not key or not cert:
            raise ValueError("the .pfx file has no certificate and key in it")
        chain = cert.public_bytes(serialization.Encoding.PEM) + b"".join(
            x.public_bytes(serialization.Encoding.PEM) for x in (extra or []))
        key_pem = _key_pem(key)
    else:
        chain, key_pem = cert_bytes, key_bytes
        key = serialization.load_pem_private_key(key_pem, None)
        cert = x509.load_pem_x509_certificate(chain)
    if cert.public_key().public_numbers() != key.public_key().public_numbers():
        raise ValueError("the key does not belong to this certificate")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)              # it must load the way the server will load it
    f = folder(data_dir)
    tmpc, tmpk = os.path.join(f, "domain.new.pem"), os.path.join(f, "domain-key.new.pem")
    with open(tmpc, "wb") as fh:
        fh.write(chain)
    with open(tmpk, "wb") as fh:
        fh.write(key_pem)
    try:
        ctx.load_cert_chain(tmpc, tmpk)
    except Exception:
        os.remove(tmpc)
        os.remove(tmpk)
        raise
    os.replace(tmpc, os.path.join(f, "domain.pem"))
    os.replace(tmpk, os.path.join(f, "domain-key.pem"))
    _CTX.pop("domain", None)
    return cert_names(os.path.join(f, "domain.pem"))


def domain_files(data_dir):
    f = folder(data_dir)
    c, k = os.path.join(f, "domain.pem"), os.path.join(f, "domain-key.pem")
    return (c, k) if os.path.exists(c) and os.path.exists(k) else (None, None)


def _ctx(which, cert, key):
    """A server context, loaded again when its file changes."""
    m = os.path.getmtime(cert)
    old = _CTX.get(which)
    if old and old[0] == m:
        return old[1]
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    _CTX[which] = (m, ctx)
    return ctx


def _sni(sock, server_name, _base):
    """The browser names the address it wants: give the real domain's certificate for that name, else the local."""
    d = STATE["data_dir"]
    try:
        c, k = domain_files(d)
        m = os.path.getmtime(c) if c else 0
        if c and _CTX.get("domain_names", (None,))[0] != m:
            _CTX["domain_names"] = (m, cert_names(c))
        if c and server_name and name_matches(server_name, _CTX["domain_names"][1]):
            sock.context = _ctx("domain", c, k)
            return None
        f = folder(d)
        sock.context = _ctx("local", os.path.join(f, "cert.pem"), os.path.join(f, "key.pem"))
    except Exception as exc:                                  # noqa: BLE001 - fall back to the first certificate
        STATE["error"] = f"certificate: {exc}"
    return None


def refresh(data_dir, local_name=None):
    """After the Admin changes the names: make the local certificate again (no restart needed)."""
    _CTX.pop("domain_names", None)
    return ensure_cert(data_dir, local_name)


def start_https(app, data_dir, port=None, local_name=None):
    """Start the https door in the background. Never stops the app if it cannot start."""
    port = port or HTTPS_PORT
    local_name = local_name or app.config.get("TOPS_LOCAL_NAME") or None
    STATE["port"] = port
    STATE["data_dir"] = data_dir
    try:
        cert, key = ensure_cert(data_dir, local_name)
        from cheroot import wsgi
        from cheroot.ssl.builtin import BuiltinSSLAdapter
        server = wsgi.Server(("0.0.0.0", port), app, numthreads=16)
        server.ssl_adapter = BuiltinSSLAdapter(cert, key)
        _log = server.error_log

        def quiet(msg="", level=20, traceback=False):      # a browser that does not trust the certificate yet
            if "lost" in str(msg) or "CERTIFICATE_UNKNOWN" in str(msg) or "peer dropped" in str(msg):
                return None                                 # is normal: do not fill the window with it
            return _log(msg, level, traceback)
        server.error_log = quiet
        try:
            server.ssl_adapter.context.sni_callback = _sni
        except AttributeError:                                # very old cheroot: local certificate only
            pass
        t = threading.Thread(target=server.start, daemon=True, name="https")
        t.start()
        STATE["running"] = True
        print(f"  Secure (camera, fingerprint / face): https://{local_name or default_local_name()}:{port}")
    except Exception as exc:                                  # noqa: BLE001
        STATE["error"] = str(exc)
        print(f"  (secure https door not started: {exc})")
    return STATE["running"]
