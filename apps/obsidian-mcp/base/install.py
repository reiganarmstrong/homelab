"""Install the verified upstream Linux amd64 tunnel client into an emptyDir."""
import hashlib
import io
import urllib.request
import zipfile
from pathlib import Path

url = "https://github.com/openai/tunnel-client/releases/download/v0.0.23/tunnel-client-v0.0.23-linux-amd64.zip"
digest = "efec9415c4a565f569d93cb535782428bf53d0ec9566afbb80a352e8525c192f"
with urllib.request.urlopen(url, timeout=90) as response:
    data = response.read(128 * 1024 * 1024)
if hashlib.sha256(data).hexdigest() != digest:
    raise SystemExit("Tunnel client digest mismatch")
with zipfile.ZipFile(io.BytesIO(data)) as archive:
    binary = Path("/opt/tunnel/tunnel-client")
    tmp = binary.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    tmp.write_bytes(archive.read(binary.name))
    tmp.chmod(0o555)
    tmp.replace(binary)
