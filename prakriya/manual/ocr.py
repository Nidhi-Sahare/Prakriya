"""Optional Tesseract OCR via its command-line interface."""
import hashlib
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OCR:
    enabled: bool = True
    executable: str = "tesseract"
    language: str = "eng"
    timeout_s: int = 20

    def available_path(self) -> str | None:
        return shutil.which(self.executable) if self.enabled else None

    def cache_key(self) -> str:
        path = self.available_path()
        try:
            modified = Path(path).stat().st_mtime_ns if path else None
        except OSError:
            modified = None
        return hashlib.sha256(repr((1, self, path, modified)).encode()).hexdigest()

    def read(self, image: bytes) -> tuple[str, str]:
        if not self.enabled:
            return "", "disabled"
        executable = self.available_path()
        if not executable:
            return "", "unavailable"
        try:
            result = subprocess.run([executable, "stdin", "stdout", "-l", self.language],
                                    input=image, capture_output=True, timeout=self.timeout_s, check=True)
        except FileNotFoundError:
            return "", "unavailable"
        except (OSError, subprocess.SubprocessError):
            return "", "failed"
        text = result.stdout.decode("utf-8", errors="replace").strip()
        return text, "extracted" if text else "empty"
