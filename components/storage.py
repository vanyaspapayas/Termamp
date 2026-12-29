import os
import smbclient
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FileEntry:
    rel_path: str   
    size: int       
    mtime: float    

class StorageManager(ABC):
    @abstractmethod
    def list_files(self) -> list[FileEntry]:
        ...

    @abstractmethod
    def open_file(self, rel_path) -> list[FileEntry]:
        ...

    @abstractmethod
    def get_path(self, rel_path) -> Path:
        ...

    @abstractmethod
    def close(self) -> None:
        ...

    def __enter__(self) -> "StorageManager":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()


class LocalStorage(StorageManager):
    def __init__(self, root):
        self.root = root
        if not self.root.is_dir():
            raise FileNotFoundError(f"Music directory not found: {self.root}")
        
    def list_files(self) -> list[FileEntry]:
        entries: list[FileEntry] = []
        for file in self.root.rglob("*"):
            if not file.is_file():
                continue
            stat = file.stat()
            rel_path = file.relative_to(self.root).as_posix()
            entries.append(FileEntry(rel_path=rel_path, size=stat.st_size, mtime=stat.st_mtime))
        return entries
    
    def open_file(self, rel_path):
        return self.get_path(rel_path).open("rb")

    def get_path(self, rel_path):
        full_path = (self.root / rel_path).resolve()
        return full_path

    def close(self) -> None:
        pass

class SMBStorage(StorageManager):
    CHUNK_SIZE = 512 * 1024

    def __init__(self, server, share, username, password, cache_dir, timeout=10):
        self.server = server
        self.share = share
        self.username = username
        self.password = password
        self.cache_dir = cache_dir
        self.timeout = timeout

        self.share_root = rf"\\{server}\{share}"
        smbclient.ClientConfig(username=username, password=password)
        smbclient.register_session(
            server,
            username=username,
            password=password,
            connection_timeout=timeout,   
        )

    def _remote_path(self, rel_path):
        return f"{self.share_root}/{rel_path.lstrip('/')}"


    def list_files(self) -> list[FileEntry]:
        result: list[FileEntry] = []
        def _walk(remote_dir: str, prefix: str = "") -> None:
            with smbclient.scandir(remote_dir) as entries:
                for entry in entries:
                    if entry.name.startswith("."):
                        continue
                    rel_path = f"{prefix}/{entry.name}" if prefix else entry.name
                    if entry.is_dir():
                        _walk(f"{remote_dir}/{entry.name}", rel_path)
                    elif entry.is_file():
                        stat = entry.smb_info
                        result.append(
                            FileEntry(
                                rel_path=rel_path,
                                size=stat.end_of_file,
                                mtime=stat.last_write_time.timestamp(),
                            )
                        )
        _walk(self.share_root)
        return result

    def open_file(self, rel_path):
        return smbclient.open_file(self._remote_path(rel_path), mode="rb", share_access="rwd")

    def get_path(self, rel_path):
        clean = rel_path.lstrip('/')
        local_path = Path(self.cache_dir / clean).resolve()
        if local_path.is_file():
            return local_path

        local_path.parent.mkdir(parents=True, exist_ok=True)
        # download the stream into separate file, idea as it is in browsers
        part_path = local_path.with_name(local_path.name + ".part")

        try:
            with self.open_file(rel_path) as src, part_path.open('wb') as dst:
                shutil.copyfileobj(src,dst,length=self.CHUNK_SIZE)
        except:
            part_path.unlink(missing_ok=True) 
            raise 
        
        os.replace(part_path,local_path)
        return local_path


    def close(self) -> None:
        smbclient.reset_connection_cache()


if __name__ == "__main__":
    storage = SMBStorage(
        server=os.environ.get("SMB_SERVER"),
        share=os.environ.get("SMB_SHARE"),
        username=os.environ["SMB_USER"],
        password=os.environ["SMB_PASS"],
        cache_dir=Path(__file__).parent / "cache")

    print("Connection successful")
    print("Files found:")
    
    files = storage.list_files()
    count = 1
    for file in files:
        print(f"{count}-th file:")
        print(f"{file.rel_path}, {file.mtime}, {file.size}")
        count+=1
