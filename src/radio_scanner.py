from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

try:
    from mutagen import File as MutagenFile
except Exception:  # pragma: no cover
    MutagenFile = None

AUDIO_EXTENSIONS = {'.mp3', '.ogg', '.wav', '.flac', '.m4a', '.aac', '.wma'}
IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp'}


@dataclass
class TrackFileInfo:
    relative_path: str
    full_path: str
    duration_ms: int = 0
    exists: bool = True


@dataclass
class StationFolderInfo:
    folder_name: str
    relative_folder: str
    icon_path: str = ''
    image_files: List[str] = field(default_factory=list)
    tracks: List[TrackFileInfo] = field(default_factory=list)


@dataclass
class ScanResult:
    workspace_root: str
    radio_dir: str
    radio_dat_path: str
    snapshot: str
    folders: List[StationFolderInfo]
    audio_files: Dict[str, TrackFileInfo]
    image_files: Dict[str, str]



def normalize_path(value: str | None) -> str:
    text = str(value or '')
    text = text.replace('\\', '/').replace('./', '').strip()
    while text.startswith('/'):
        text = text[1:]
    return text


class WorkspaceLocator:
    @staticmethod
    def detect(base_dir: str | Path) -> tuple[Path, Path, Optional[Path]]:
        start = Path(base_dir).resolve()
        candidates = [start] + list(start.parents)
        for root in candidates:
            radio_dir = root / 'data' / 'radio'
            radio_dat_path = root / 'radio.dat'
            if radio_dir.is_dir():
                if not radio_dat_path.exists():
                    alt = radio_dir / 'radio.dat'
                    if alt.exists():
                        radio_dat_path = alt
                return root, radio_dir, radio_dat_path if radio_dat_path.exists() else None

        radio_dir = start
        radio_dat_path = start / 'radio.dat'
        return start, radio_dir, radio_dat_path if radio_dat_path.exists() else None


class FolderScanner:
    def __init__(self, workspace_root: str | Path):
        root, radio_dir, radio_dat_path = WorkspaceLocator.detect(workspace_root)
        self.workspace_root = root
        self.radio_dir = radio_dir
        self.radio_dat_path = radio_dat_path or (root / 'radio.dat')

    def compute_snapshot(self) -> str:
        parts: list[str] = [str(self.radio_dir)]
        if self.radio_dat_path.exists():
            stat = self.radio_dat_path.stat()
            parts.append(f"radio.dat:{stat.st_mtime_ns}:{stat.st_size}")

        if self.radio_dir.exists():
            for current_root, dirnames, filenames in os.walk(self.radio_dir):
                dirnames.sort()
                filenames.sort()
                for filename in filenames:
                    path = Path(current_root) / filename
                    try:
                        stat = path.stat()
                    except OSError:
                        continue
                    rel = normalize_path(path.relative_to(self.radio_dir).as_posix())
                    parts.append(f"{rel}:{stat.st_mtime_ns}:{stat.st_size}")
        return hashlib.sha1('\n'.join(parts).encode('utf-8', 'ignore')).hexdigest()

    def _read_duration_ms(self, path: Path) -> int:
        if MutagenFile is None:
            return 0
        try:
            metadata = MutagenFile(path)
            if metadata is None or getattr(metadata, 'info', None) is None:
                return 0
            length = float(getattr(metadata.info, 'length', 0.0) or 0.0)
            if length <= 0:
                return 0
            return max(0, int(round(length * 1000)))
        except Exception:
            return 0

    def scan(self) -> ScanResult:
        folders: dict[str, StationFolderInfo] = {}
        audio_files: dict[str, TrackFileInfo] = {}
        image_files: dict[str, str] = {}

        if self.radio_dir.exists():
            for current_root, dirnames, filenames in os.walk(self.radio_dir):
                dirnames.sort()
                filenames.sort()
                for filename in filenames:
                    full_path = Path(current_root) / filename
                    rel = normalize_path(full_path.relative_to(self.radio_dir).as_posix())
                    ext = full_path.suffix.lower()
                    parts = rel.split('/')
                    if len(parts) < 2:
                        continue
                    folder_key = parts[0]
                    folder = folders.setdefault(
                        folder_key,
                        StationFolderInfo(folder_name=folder_key, relative_folder=folder_key),
                    )
                    if ext in AUDIO_EXTENSIONS:
                        info = TrackFileInfo(
                            relative_path=rel,
                            full_path=str(full_path),
                            duration_ms=self._read_duration_ms(full_path),
                        )
                        folder.tracks.append(info)
                        audio_files[rel.lower()] = info
                    elif ext in IMAGE_EXTENSIONS:
                        image_files[rel.lower()] = rel
                        folder.image_files.append(rel)
                        in_root = len(parts) == 2
                        if filename.lower().startswith('icon.') and in_root:
                            folder.icon_path = rel
                        elif not folder.icon_path and in_root:
                            folder.icon_path = rel

        result_folders = list(folders.values())
        result_folders.sort(key=lambda item: item.folder_name.lower())
        for folder in result_folders:
            folder.tracks.sort(key=lambda item: item.relative_path.lower())
            folder.image_files.sort(key=str.lower)

        return ScanResult(
            workspace_root=str(self.workspace_root),
            radio_dir=str(self.radio_dir),
            radio_dat_path=str(self.radio_dat_path),
            snapshot=self.compute_snapshot(),
            folders=result_folders,
            audio_files=audio_files,
            image_files=image_files,
        )
