"""A throwaway certificate authority. Every container trusts only this one, so nothing can talk to a live system by accident."""
import datetime, os, pathlib
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID as Eku, NameOID


def _name(s):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, s)])


def _pem(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def write(hosts):
    """The door's certificate for all addresses, and one for Postgres."""
    _leaf(hosts, "/door/door.crt", "/door/door.key")
    if not pathlib.Path("/pgtls/server.key").exists():
        _leaf(["sst-postgres"], "/pgtls/server.crt", "/pgtls/server.key")
        for f in ("/pgtls/server.crt", "/pgtls/server.key"):
            os.chown(f, 70, 70)  # the user postgres in postgres:18-alpine
            os.chmod(f, 0o600)


def authority():
    """Makes it once. Everything here that opens a connection needs it, so this comes before all else."""
    now, day = datetime.datetime.now(datetime.timezone.utc), datetime.timedelta(days=1)
    ca_file, key_file = pathlib.Path("/ca/ca-certificates.crt"), pathlib.Path("/state/ca.key")
    if not key_file.exists():
        k = ec.generate_private_key(ec.SECP256R1())
        c = (x509.CertificateBuilder().subject_name(_name("Silicon system test")).issuer_name(_name("Silicon system test")).public_key(k.public_key())
             .serial_number(x509.random_serial_number()).not_valid_before(now - day).not_valid_after(now + 30 * day)
             .add_extension(x509.BasicConstraints(True, None), True)
             .add_extension(x509.KeyUsage(True, False, False, False, False, True, True, False, False), True)
             .add_extension(x509.SubjectKeyIdentifier.from_public_key(k.public_key()), False).sign(k, hashes.SHA256()))
        key_file.write_bytes(_pem(k))
        ca_file.write_bytes(c.public_bytes(serialization.Encoding.PEM))
        os.chmod(ca_file, 0o644)
    return ca_file, key_file


def _leaf(hosts, crt, key):
    now, day = datetime.datetime.now(datetime.timezone.utc), datetime.timedelta(days=1)
    ca_file, key_file = authority()
    ca_key = serialization.load_pem_private_key(key_file.read_bytes(), None)
    ca = x509.load_pem_x509_certificate(ca_file.read_bytes())
    k = ec.generate_private_key(ec.SECP256R1())
    c = (x509.CertificateBuilder().subject_name(_name("door")).issuer_name(ca.subject).public_key(k.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now - day).not_valid_after(now + 20 * day)
         .add_extension(x509.SubjectAlternativeName([x509.DNSName(h) for h in sorted(set(hosts))]), False)
         .add_extension(x509.BasicConstraints(False, None), True)
         .add_extension(x509.ExtendedKeyUsage([Eku.SERVER_AUTH]), False)
         .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False).sign(ca_key, hashes.SHA256()))
    pathlib.Path(key).write_bytes(_pem(k))
    pathlib.Path(crt).write_bytes(c.public_bytes(serialization.Encoding.PEM) + ca_file.read_bytes())
