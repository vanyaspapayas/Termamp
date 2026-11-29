import os
import smbclient

SERVER = "192.168.0.121" # a subject to change, got to work around somehow
SHARE = "music"

USERNAME = os.environ["SMB_USER"]
PASSWORD = os.environ["SMB_PASS"]

smbclient.register_session(
    SERVER,
    username=USERNAME,
    password=PASSWORD,
    connection_timeout=10,   
)

share_root = rf"\\{SERVER}\{SHARE}"

print("Succesfully connected to termamp smb server")
# for entry in smbclient.scandir(share_root):
#     kind = "DIR " if entry.is_dir() else "FILE"
#     size = entry.stat().st_size
#     print(f"{kind}  {size:>10} bytes  {entry.name}")

# remote_file = rf"{share_root}\aphex\hi.txt"
# with smbclient.open_file(remote_file, mode="rb") as f:
#     first_bytes = f.read(64)
#     print(f"Read {len(first_bytes)} bytes from remote file")

print("Done")