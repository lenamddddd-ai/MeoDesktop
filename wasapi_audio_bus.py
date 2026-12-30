# -*- coding: utf-8 -*-
"""
================================================================================
🔊 SHARED WASAPI LOOPBACK AUDIO BUS — Thu Âm Thanh Hệ Thống Thực (Loa / Tai Nghe)
  - Bắt trực tiếp nguồn Output Loopback của Windows (YouTube / Spotify / nhạc máy)
    qua `soundcard` (ưu tiên) hoặc `pyaudiowpatch` (dự phòng), TUYỆT ĐỐI không dùng micro.
  - Tính phổ FFT thang log 64 dải (35 Hz -> 14 kHz, tách rõ Bass / Mid / Treble)
    kèm Auto-Gain Control (AGC đỉnh trượt 2.5s) và Fast Attack (0.65) / Smooth Decay (0.18).
  - Tự động kết nối lại sau 1.5s khi đổi tai nghe / loa, không bao giờ crash khi im lặng.
  - Dùng chung 1 luồng duy nhất cho cả Sóng 4 Cạnh & Vòng Tròn Phổ 360° (0% lãng phí CPU).
================================================================================
"""

from collections import deque
import threading
import time
import warnings
import numpy as np


class WasapiLoopbackAudioBus:
    """Singleton-style shared WASAPI Loopback FFT provider cho các Visualizer của Con Mèo."""

    NUM_BANDS = 64
    ATTACK = 0.65
    DECAY = 0.18
    SILENCE_RMS_THRESHOLD = 0.00018
    ROLLING_PEAK_WINDOW_SEC = 2.5
    RECONNECT_DELAY_SEC = 1.5

    def __init__(self, pet_app=None):
        self.pet = pet_app
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None
        self._consumers = set()

        self._bands = [0.0] * self.NUM_BANDS
        self._bass = 0.0
        self._mid = 0.0
        self._treble = 0.0
        self._is_silent = True
        self._last_rms = 0.0
        self._agc_peak = 0.012
        self._peak_history = deque()
        self._last_chunk_mono = 0.0

        self.device_name = ""
        self.sample_rate = 0
        self.backend = "none"

    @staticmethod
    def _build_log_freq_table(n_fft, sample_rate, num_bands=64):
        f_min = 35.0
        f_max = min(14000.0, float(sample_rate) * 0.45)
        ratio = (f_max / f_min) ** (1.0 / float(max(1, num_bands - 1)))
        hz_per_bin = float(sample_rate) / float(max(1, n_fft))
        max_bin = float(n_fft // 2 - 1)

        coords = []
        weights = []
        bass_end = 0
        mid_end = 0
        for i in range(num_bands):
            fc = f_min * (ratio ** i)
            coords.append(max(1.0, min(max_bin, fc / hz_per_bin)))
            if fc <= 110.0:
                weights.append(3.10)   # Sub-Bass
                bass_end = i + 1
            elif fc <= 220.0:
                weights.append(2.55)   # Bass / Kick
                bass_end = i + 1
            elif fc <= 750.0:
                weights.append(1.85)   # Low-Mid
                mid_end = i + 1
            elif fc <= 2800.0:
                weights.append(1.55)   # Mid / Vocal
                mid_end = i + 1
            elif fc <= 6500.0:
                weights.append(1.45)   # Presence / Snare
            else:
                weights.append(1.38)   # Treble / Hi-hat (bù nhẹ để dải cao vẫn nảy đẹp)
        return (
            np.asarray(coords, dtype=np.float32),
            np.asarray(weights, dtype=np.float32),
            max(6, bass_end),
            max(bass_end + 8, mid_end),
        )

    def _smooth_and_publish(self, raw_bands, raw_bass, raw_mid, raw_treble, is_silent, rms):
        with self._lock:
            cur = self._bands
            n_b = self.NUM_BANDS
            atk = self.ATTACK
            dec = self.DECAY
            for i in range(n_b):
                rv = max(0.0, min(1.0, float(raw_bands[i])))
                al = atk if rv > cur[i] else dec
                nv = cur[i] + (rv - cur[i]) * al
                cur[i] = 0.0 if (rv == 0.0 and nv < 0.004) else nv

            for attr, rv in (("_bass", raw_bass), ("_mid", raw_mid), ("_treble", raw_treble)):
                rv_c = max(0.0, min(1.0, float(rv)))
                old = getattr(self, attr)
                al = atk if rv_c > old else dec
                nv = old + (rv_c - old) * al
                setattr(self, attr, 0.0 if (rv_c == 0.0 and nv < 0.004) else nv)

            self._is_silent = bool(is_silent)
            self._last_rms = float(rms)

    def _process_pcm_mono(self, mono_chunk, fft_ring, hann, bin_coords, band_weights, bass_end, mid_end, now_m):
        self._last_chunk_mono = now_m
        rms = float(np.sqrt(np.mean(mono_chunk * mono_chunk))) if len(mono_chunk) > 0 else 0.0

        if rms < self.SILENCE_RMS_THRESHOLD:
            cutoff = now_m - self.ROLLING_PEAK_WINDOW_SEC
            while self._peak_history and self._peak_history[0][0] < cutoff:
                self._peak_history.popleft()
            self._smooth_and_publish([0.0] * self.NUM_BANDS, 0.0, 0.0, 0.0, True, rms)
            return

        n_fft = len(hann)
        spec = np.abs(np.fft.rfft(fft_ring * hann)) / float(n_fft)
        spec_bins = np.arange(len(spec), dtype=np.float32)
        interp_mags = np.interp(bin_coords, spec_bins, spec)
        weighted = interp_mags * band_weights * 2.5

        frame_peak = float(np.max(weighted)) if len(weighted) > 0 else 0.0
        self._peak_history.append((now_m, frame_peak))
        cutoff = now_m - self.ROLLING_PEAK_WINDOW_SEC
        while self._peak_history and self._peak_history[0][0] < cutoff:
            self._peak_history.popleft()

        rolling_peak = max((p for _, p in self._peak_history), default=frame_peak)
        target_peak = max(1e-5, rolling_peak)
        if target_peak > self._agc_peak:
            self._agc_peak = self._agc_peak * 0.38 + target_peak * 0.62
        else:
            self._agc_peak = self._agc_peak * 0.86 + target_peak * 0.14

        denom = max(1e-5, self._agc_peak * 0.96)
        norm = np.clip(weighted / denom, 0.0, 1.0)
        # Nâng động nhẹ để cả âm lượng trung bình trên YouTube cũng đánh bật dứt khoát
        norm = np.power(norm, 0.82)

        raw_bass = float(np.max(norm[:bass_end]) * 0.65 + np.mean(norm[:bass_end]) * 0.35)
        raw_mid = float(np.mean(norm[bass_end:mid_end])) if mid_end > bass_end else 0.0
        raw_treble = float(np.mean(norm[mid_end:])) if self.NUM_BANDS > mid_end else 0.0
        self._smooth_and_publish(norm.tolist(), raw_bass, raw_mid, raw_treble, False, rms)

    def _run_soundcard_loop(self):
        try:
            import soundcard as sc
            warnings.filterwarnings("ignore", category=getattr(sc, "SoundcardRuntimeWarning", Warning))
        except Exception:
            return False

        n_fft = 2048
        chunk = 1024
        hann = np.hanning(n_fft).astype(np.float32)

        while not self._stop_event.is_set():
            try:
                spk = sc.default_speaker()
                if spk is None:
                    raise RuntimeError("No default Windows output speaker")
                lb_mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
                dev_name = str(spk.name)
                sr = 48000
                bin_coords, band_weights, bass_end, mid_end = self._build_log_freq_table(n_fft, sr, self.NUM_BANDS)
                fft_ring = np.zeros(n_fft, dtype=np.float32)

                with lb_mic.recorder(samplerate=sr, blocksize=chunk) as rec:
                    self.device_name = dev_name
                    self.sample_rate = sr
                    self.backend = "soundcard"
                    print(f"[WASAPI-BUS] Hooked Windows Output Loopback: {dev_name} ({sr} Hz) [soundcard]: OK", flush=True)
                    while not self._stop_event.is_set():
                        data = rec.record(numframes=chunk)
                        if data is None or len(data) == 0:
                            continue
                        mono = data.mean(axis=1).astype(np.float32) if data.ndim > 1 else data.astype(np.float32)
                        take = min(len(mono), n_fft)
                        if take >= n_fft:
                            fft_ring[:] = mono[-n_fft:]
                        else:
                            fft_ring[:-take] = fft_ring[take:]
                            fft_ring[-take:] = mono
                        self._process_pcm_mono(mono, fft_ring, hann, bin_coords, band_weights, bass_end, mid_end, time.monotonic())
            except Exception as exc:
                if self._stop_event.is_set():
                    break
                print(f"[WASAPI-BUS] soundcard loopback error ({exc}) -> reconnecting in {self.RECONNECT_DELAY_SEC:.1f}s...", flush=True)
                self._peak_history.clear()
                self._smooth_and_publish([0.0] * self.NUM_BANDS, 0.0, 0.0, 0.0, True, 0.0)
                self._stop_event.wait(self.RECONNECT_DELAY_SEC)
        return True

    def _run_pyaudiowpatch_loop(self):
        try:
            import pyaudiowpatch as pyaudio
        except Exception:
            return False

        n_fft = 2048
        chunk = 1024
        hann = np.hanning(n_fft).astype(np.float32)

        while not self._stop_event.is_set():
            p = None
            stream = None
            try:
                p = pyaudio.PyAudio()
                wasapi_info = p.get_host_api_info_by_type(pyaudio.paWASAPI)
                default_out = p.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
                target_lb = None
                if default_out.get("isLoopbackDevice"):
                    target_lb = default_out
                else:
                    for lb in p.get_loopback_device_info_generator():
                        if default_out["name"] in lb["name"]:
                            target_lb = lb
                            break
                if target_lb is None:
                    raise RuntimeError("No WASAPI loopback output device found")

                dev_name = str(target_lb.get("name", "WASAPI Output Loopback"))
                sr = int(target_lb.get("defaultSampleRate", 48000) or 48000)
                ch = max(1, min(2, int(target_lb.get("maxInputChannels", 2) or 2)))
                bin_coords, band_weights, bass_end, mid_end = self._build_log_freq_table(n_fft, sr, self.NUM_BANDS)
                fft_ring = np.zeros(n_fft, dtype=np.float32)

                stream = p.open(
                    format=pyaudio.paInt16,
                    channels=ch,
                    rate=sr,
                    frames_per_buffer=chunk,
                    input=True,
                    input_device_index=int(target_lb["index"]),
                )
                self.device_name = dev_name
                self.sample_rate = sr
                self.backend = "pyaudiowpatch"
                print(f"[WASAPI-BUS] Hooked Windows Output Loopback: {dev_name} ({sr} Hz) [pyaudiowpatch]: OK", flush=True)

                while not self._stop_event.is_set():
                    raw = stream.read(chunk, exception_on_overflow=False)
                    if not raw:
                        continue
                    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                    n_fr = len(samples) // ch if ch > 1 else len(samples)
                    mono = samples[:n_fr * ch].reshape(-1, ch).mean(axis=1) if ch > 1 else samples[:n_fr]
                    take = min(len(mono), n_fft)
                    if take >= n_fft:
                        fft_ring[:] = mono[-n_fft:]
                    else:
                        fft_ring[:-take] = fft_ring[take:]
                        fft_ring[-take:] = mono
                    self._process_pcm_mono(mono, fft_ring, hann, bin_coords, band_weights, bass_end, mid_end, time.monotonic())
            except Exception as exc:
                if self._stop_event.is_set():
                    break
                print(f"[WASAPI-BUS] pyaudiowpatch loopback error ({exc}) -> reconnecting in {self.RECONNECT_DELAY_SEC:.1f}s...", flush=True)
                self._peak_history.clear()
                self._smooth_and_publish([0.0] * self.NUM_BANDS, 0.0, 0.0, 0.0, True, 0.0)
            finally:
                if stream is not None:
                    try:
                        stream.stop_stream()
                        stream.close()
                    except Exception:
                        pass
                if p is not None:
                    try:
                        p.terminate()
                    except Exception:
                        pass
            if not self._stop_event.is_set():
                self._stop_event.wait(self.RECONNECT_DELAY_SEC)
        return True

    def _audio_worker(self):
        if not self._run_soundcard_loop():
            if not self._run_pyaudiowpatch_loop():
                print("[WASAPI-BUS] No WASAPI loopback library available; staying cleanly idle.", flush=True)

    def acquire(self, consumer_id):
        """Đăng ký 1 visualizer dùng âm thanh thực; tự mở luồng WASAPI Loopback nếu chưa chạy."""
        self._consumers.add(str(consumer_id))
        if self._thread is None or not self._thread.is_alive():
            self._stop_event.clear()
            self._peak_history.clear()
            self._agc_peak = 0.012
            t = threading.Thread(target=self._audio_worker, daemon=True, name="MeoWasapiAudioBus")
            self._thread = t
            t.start()

    def release(self, consumer_id):
        """Hủy đăng ký visualizer; khi không còn visualizer nào -> dừng hẳn luồng thu âm (0% CPU)."""
        self._consumers.discard(str(consumer_id))
        if not self._consumers:
            self.stop()

    def stop(self):
        self._consumers.clear()
        self._stop_event.set()
        t = self._thread
        self._thread = None
        if t is not None and t.is_alive():
            try:
                t.join(timeout=0.45)
            except Exception:
                pass
        with self._lock:
            self._bands = [0.0] * self.NUM_BANDS
            self._bass = 0.0
            self._mid = 0.0
            self._treble = 0.0
            self._is_silent = True

    def read_snapshot(self):
        """
        Trả về `(bands_64, bass, mid, treble, audio_live)`.
        Ưu tiên lấy từ bus WASAPI Loopback trực tiếp; nếu `pet.music_visualizer` đang chạy và bus chưa có mẫu
        thì tự động đồng bộ luôn từ `pet.music_visualizer` để không bao giờ bị trễ.
        """
        with self._lock:
            silent = self._is_silent
            if not silent:
                return list(self._bands), float(self._bass), float(self._mid), float(self._treble), True

        vis = getattr(self.pet, "music_visualizer", None)
        if vis is not None and getattr(vis, "active", False):
            try:
                with vis._lock:
                    vb = list(vis._bands)
                    vbass = float(vis._bass_pulse)
                    vsil = bool(getattr(vis, "_is_silent", False))
                if not vsil and (max(vb) if vb else 0.0) >= 0.006:
                    n = len(vb)
                    vmid = sum(vb[n // 4:(3 * n) // 4]) / float(max(1, n // 2))
                    vtreb = sum(vb[(3 * n) // 4:]) / float(max(1, n - (3 * n) // 4))
                    return vb, vbass, vmid, vtreb, True
            except Exception:
                pass

        return [0.0] * self.NUM_BANDS, 0.0, 0.0, 0.0, False
