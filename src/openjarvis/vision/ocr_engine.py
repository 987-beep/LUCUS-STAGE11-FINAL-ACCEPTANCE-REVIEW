"""Milestone 6.2: Local OCR Engine using native Windows.Media.Ocr.

Uses built-in Windows 10 WinRT OCR (no downloads, no cloud, no extra packages).
Honest language reporting: only installed Windows OCR language packs are supported.
All extracted text is marked untrustedContent=True.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List

from openjarvis.vision.local_vlm import VisionError, validate_and_resize_image


class OCRError(VisionError):
    """Raised when local OCR fails or requested language is unavailable."""


def list_ocr_languages() -> Dict[str, Any]:
    """Query installed Windows.Media.Ocr recognizer languages."""
    ps = (
        "[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null; "
        "[Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | "
        "ForEach-Object { @{ tag=$_.LanguageTag; name=$_.DisplayName } } | ConvertTo-Json -Compress"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=10,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            return {"available": False, "engine": "windows_media_ocr", "languages": [], "reason": proc.stderr.strip()[:240]}
        raw = proc.stdout.strip()
        if not raw:
            return {"available": False, "engine": "windows_media_ocr", "languages": [], "reason": "No languages installed."}
        parsed = json.loads(raw)
        langs = parsed if isinstance(parsed, list) else [parsed]
        return {"available": True, "engine": "windows_media_ocr", "languages": langs, "hindiSupported": any(str(l.get("tag", "")).startswith("hi") for l in langs)}
    except Exception as exc:
        return {"available": False, "engine": "windows_media_ocr", "languages": [], "reason": str(exc)}


def extract_text_from_image_bytes(
    raw_bytes: bytes,
    *,
    language: str = "en-US",
    timeout_s: float = 20.0,
) -> Dict[str, Any]:
    """Run native Windows.Media.Ocr on a validated image, returning text and bounding boxes."""
    png_bytes = validate_and_resize_image(raw_bytes, max_dim=2048)
    lang_info = list_ocr_languages()
    avail_tags = [str(l.get("tag", "")) for l in lang_info.get("languages", [])]
    if not lang_info.get("available") or not avail_tags:
        raise OCRError("Windows.Media.Ocr is unavailable on this host.")
    if language not in avail_tags:
        raise OCRError(f"OCR language '{language}' is not installed. Installed: {avail_tags}")

    with tempfile.TemporaryDirectory(prefix="lucus_ocr_") as tmp_dir:
        img_path = Path(tmp_dir) / f"ocr_{uuid.uuid4().hex}.png"
        img_path.write_bytes(png_bytes)
        ps = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:LUCUS_OCR_IMG)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$lang = New-Object Windows.Globalization.Language($env:LUCUS_OCR_LANG)
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
$res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = @()
foreach ($ln in $res.Lines) {
    $words = @()
    foreach ($w in $ln.Words) {
        $r = $w.BoundingRect
        $words += @{ text=$w.Text; x=[math]::Round($r.X,1); y=[math]::Round($r.Y,1); width=[math]::Round($r.Width,1); height=[math]::Round($r.Height,1) }
    }
    $lines += @{ text=$ln.Text; words=$words }
}
@{ text=$res.Text; width=$bitmap.PixelWidth; height=$bitmap.PixelHeight; lines=$lines } | ConvertTo-Json -Depth 5 -Compress
"""
        import os
        env = os.environ.copy()
        env["LUCUS_OCR_IMG"] = str(img_path)
        env["LUCUS_OCR_LANG"] = language
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=timeout_s,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            if proc.returncode != 0:
                raise OCRError(f"OCR execution failed: {proc.stderr.strip()[:240]}")
            data = json.loads(proc.stdout.strip() or "{}")
            return {
                "ok": True,
                "engine": "windows_media_ocr",
                "language": language,
                "untrustedContent": True,
                "imageWidth": int(data.get("width", 0)),
                "imageHeight": int(data.get("height", 0)),
                "text": str(data.get("text", "")),
                "lines": data.get("lines", []) or [],
            }
        finally:
            try:
                img_path.unlink(missing_ok=True)
            except OSError:
                pass
