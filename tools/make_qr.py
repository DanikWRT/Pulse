"""Create a private QR file for an initialized installation."""
import argparse
import hashlib
import os
from pathlib import Path
from urllib.parse import urlsplit
import qrcode

if os.name == 'posix':
    os.umask(0o077)
p = argparse.ArgumentParser()
p.add_argument('origin', help='Exact base URL for this installation')
p.add_argument('--data', type=Path, default=Path(__file__).resolve().parents[1] / 'var')
args = p.parse_args()
url = urlsplit(args.origin)
if not url.hostname or url.username or url.password or url.path not in ('','/') or url.query or url.fragment:
    p.error('Expected an origin without credentials or path')
if url.scheme != 'https' and not (url.scheme=='http' and url.hostname=='127.0.0.1'):
    p.error('LAN requires HTTPS')
key = (args.data / 'access').read_text().strip()
image = args.data / 'Private-Ritm.png'
qrcode.make(args.origin.rstrip('/') + '/#' + key).save(str(image))
(args.data / 'qr.sha256').write_text(hashlib.sha256(image.read_bytes()).hexdigest())
print('Private file:', image)
