import shutil
import time
import urllib.request
from pathlib import Path

UA = "company-analyze-etl/0.1 (local development)"


def get_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as res:
        return res.read().decode("utf-8", errors="replace")


def download(url: str, dest: Path, overwrite: bool = False, pause: float = 1.0) -> Path:
    """url を dest に保存する。既にあればそのまま返す（overwrite=True で取り直す）。"""
    if dest.exists() and not overwrite:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    tmp = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(req, timeout=600) as res, open(tmp, "wb") as f:
        shutil.copyfileobj(res, f, length=1 << 20)
    tmp.rename(dest)
    time.sleep(pause)  # 公的サイトへの配慮
    return dest
