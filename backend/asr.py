"""本地语音识别：sherpa-onnx + Qwen3-ASR 0.6B int8。

前端把录音转成 16kHz 单声道 16-bit WAV 后上传到 ``POST /api/v1/asr``。
模型权重放在仓库外的 ``../models/``，通过 ``--asr-model`` 指定目录。
识别器懒加载，所有解码串行执行（sherpa-onnx 的流非线程安全）。
"""
from __future__ import annotations

import importlib.util
import io
import logging
import os
import threading
import wave
from pathlib import Path
from typing import Any

import numpy as np

from backend.asr_errors import AsrUnavailable

log = logging.getLogger(__name__)

# add_dll_directory 返回的句柄必须保持存活，否则目录会立即失效。
_DLL_HANDLES: list = []

REQUIRED_FILES = (
    "conv_frontend.onnx",
    "encoder.int8.onnx",
    "decoder.int8.onnx",
)


def decode_wav(data: bytes) -> tuple[int, np.ndarray]:
    """把 WAV 字节解析为 (采样率, float32 单声道样本)。"""
    try:
        with wave.open(io.BytesIO(data), "rb") as handle:
            channels = handle.getnchannels()
            width = handle.getsampwidth()
            rate = handle.getframerate()
            frames = handle.readframes(handle.getnframes())
    except (wave.Error, EOFError) as exc:
        raise ValueError("音频不是有效的 WAV 文件") from exc
    if width != 2:
        raise ValueError("仅支持 16 位 PCM WAV")
    if not frames:
        raise ValueError("音频为空")
    audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return rate, audio


def trim_silence(audio: np.ndarray, rate: int, padding: float = 0.2) -> np.ndarray:
    """裁掉首尾静音，保留 padding 秒余量；整段静音时原样返回。"""
    frame = max(1, int(rate * 0.02))
    if audio.size <= frame * 2:
        return audio
    frames = audio[: audio.size // frame * frame].reshape(-1, frame)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    peak = float(rms.max())
    if peak <= 0:
        return audio
    voiced = np.flatnonzero(rms > peak * 0.08)
    if voiced.size == 0:
        return audio
    pad = int(rate * padding)
    start = max(0, int(voiced[0]) * frame - pad)
    end = min(audio.size, (int(voiced[-1]) + 1) * frame + pad)
    return audio[start:end]


def add_torch_cuda_dlls() -> bool:
    """把 torch 自带的 CUDA/cuDNN DLL 目录加入搜索路径（不导入 torch）。

    ONNX Runtime 通过 LoadLibrary 加载 provider DLL，依赖项解析依赖 PATH；
    仅靠 add_dll_directory 不够（实测 cublasLt64_12.dll 仍找不到），因此同时前置 PATH。
    """
    try:
        spec = importlib.util.find_spec("torch")
    except (ImportError, ValueError):
        return False
    if spec is None or not spec.origin:
        return False
    lib = Path(spec.origin).parent / "lib"
    if not lib.is_dir():
        return False
    if str(lib) not in os.environ.get("PATH", "").split(os.pathsep):
        os.environ["PATH"] = str(lib) + os.pathsep + os.environ.get("PATH", "")
    try:
        _DLL_HANDLES.append(os.add_dll_directory(str(lib)))
    except (AttributeError, OSError):
        pass
    return True


def cuda_available() -> bool:
    """探测 CUDA provider 的关键依赖能否加载（Windows 用 ctypes）。"""
    if os.name != "nt":
        return True
    try:
        import ctypes

        ctypes.WinDLL("cublasLt64_12.dll")
        ctypes.WinDLL("cudnn64_9.dll")
        return True
    except OSError:
        return False


class Qwen3Asr:
    """懒加载的 Qwen3-ASR 识别器；provider=cuda 失败时自动回退 CPU。"""

    def __init__(
        self,
        model_dir: Path,
        provider: str = "cpu",
        num_threads: int = 4,
        max_new_tokens: int = 256,
        max_total_len: int = 512,
    ):
        self.model_dir = Path(model_dir)
        self.provider = provider
        self.active_provider: str | None = None
        self.num_threads = num_threads
        self.max_new_tokens = max_new_tokens
        self.max_total_len = max_total_len
        if not self.model_dir.is_dir():
            raise RuntimeError(f"ASR 模型目录不存在：{self.model_dir}")
        missing = [name for name in REQUIRED_FILES if not (self.model_dir / name).is_file()]
        if not (self.model_dir / "tokenizer").is_dir():
            missing.append("tokenizer/")
        if missing:
            raise RuntimeError(f"ASR 模型缺少文件：{', '.join(missing)}")
        self._lock = threading.Lock()
        self._recognizer = None

    def _create(self, sherpa_onnx, provider: str):
        return sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
            conv_frontend=str(self.model_dir / "conv_frontend.onnx"),
            encoder=str(self.model_dir / "encoder.int8.onnx"),
            decoder=str(self.model_dir / "decoder.int8.onnx"),
            tokenizer=str(self.model_dir / "tokenizer"),
            num_threads=self.num_threads,
            max_total_len=self.max_total_len,
            max_new_tokens=self.max_new_tokens,
            provider=provider,
        )

    def _load(self) -> None:
        use_cuda = self.provider == "cuda"
        if use_cuda:
            add_torch_cuda_dlls()
            if not cuda_available():
                log.warning("CUDA 依赖缺失，回退 CPU 语音识别")
                use_cuda = False
        import sherpa_onnx

        try:
            self._recognizer = self._create(sherpa_onnx, "cuda" if use_cuda else "cpu")
            self.active_provider = "cuda" if use_cuda else "cpu"
        except Exception:
            if not use_cuda:
                raise
            log.warning("CUDA 不可用，回退 CPU 语音识别", exc_info=True)
            self._recognizer = self._create(sherpa_onnx, "cpu")
            self.active_provider = "cpu"

    def warmup(self) -> str:
        """提前加载模型（含回退判定），返回实际生效的 provider。"""
        with self._lock:
            if self._recognizer is None:
                self._load()
            return self.active_provider or self.provider

    def transcribe(self, data: bytes) -> str:
        rate, audio = decode_wav(data)
        audio = trim_silence(audio, rate)
        with self._lock:
            if self._recognizer is None:
                self._load()
            stream = self._recognizer.create_stream()
            stream.accept_waveform(rate, audio)
            self._recognizer.decode_stream(stream)
            text = (stream.result.text or "").strip()
        if not text:
            raise ValueError("没有识别到语音内容")
        return text


class RemoteQwen3Asr:
    """通过 OpenAI 兼容接口（SiliconFlow）调用 Qwen3-ASR。"""

    def __init__(
        self,
        api_key: str,
        url: str,
        model: str = "Qwen/Qwen3-ASR-1.7B",
        timeout: float = 60,
    ):
        if not api_key:
            raise ValueError("缺少语音识别 API Key")
        self.api_key = api_key
        self.url = url
        self.model = model
        self.timeout = timeout

    def warmup(self) -> str:
        return "remote"

    def transcribe(self, data: bytes) -> str:
        decode_wav(data)  # 先本地校验，坏音频不发请求
        import requests

        try:
            response = requests.post(
                self.url,
                headers={"Authorization": f"Bearer {self.api_key}"},
                data={"model": self.model},
                files={"file": ("speech.wav", data, "audio/wav")},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise AsrUnavailable(f"语音识别服务连接失败：{exc}") from exc
        if response.status_code in (401, 403):
            raise AsrUnavailable("语音识别服务鉴权失败")
        if response.status_code >= 500:
            raise AsrUnavailable(f"语音识别服务暂不可用（{response.status_code}）")
        if response.status_code >= 400:
            raise ValueError(f"语音识别服务拒绝了请求（{response.status_code}）")
        try:
            payload = response.json()
        except ValueError as exc:
            raise AsrUnavailable("语音识别服务返回了无效响应") from exc
        if not isinstance(payload, dict):
            raise AsrUnavailable("语音识别服务返回了无效响应")
        text = str(payload.get("text") or payload.get("result") or "").strip()
        if not text:
            raise ValueError("没有识别到语音内容")
        return text


class FallbackAsr:
    """优先使用远程引擎；远程不可用时回退本地引擎。"""

    def __init__(self, primary: Any, fallback: Any):
        self.primary = primary
        self.fallback = fallback

    def warmup(self) -> str:
        used = self.fallback.warmup()
        return f"remote+local({used})"

    def transcribe(self, data: bytes) -> str:
        try:
            return self.primary.transcribe(data)
        except ValueError:
            raise  # 音频本身有问题，回退本地也无意义
        except Exception as exc:  # noqa: BLE001 - 远程任何故障都回退本地
            log.warning("远程语音识别失败，回退本地：%s", exc)
            return self.fallback.transcribe(data)
