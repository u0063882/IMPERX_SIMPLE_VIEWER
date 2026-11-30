"""Aravis 0.8 / Windows PySide6 viewer v0.5 (Mono8 only).
Run from VS Code with camera_viewer interpreter. Q/Escape closes preview.
No camera settings are saved to nonvolatile memory.
"""
import ctypes as C
import os
from pathlib import Path
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap, QShortcut, QKeySequence
from PySide6.QtWidgets import QApplication, QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout, QSizePolicy, QSlider, QSpinBox, QGroupBox, QFormLayout, QCheckBox

BIN = Path(os.environ.get("ARAVIS_BIN", r"C:\msys64\ucrt64\bin"))
CAMERA = b"Imperx, inc.-GEV_B1620M-440433"
P = C.c_void_p
I = C.c_int
U = C.c_uint
S = C.c_char_p
E = C.POINTER(P)

class GError(C.Structure):
    _fields_ = [("domain", U), ("code", I), ("message", S)]

def bind(lib, name, result, *args):
    f = getattr(lib, name)
    f.restype = result
    f.argtypes = args
    return f

def main():
    dll_dir = os.add_dll_directory(str(BIN))
    try:
        arv = C.CDLL(str(BIN / "libaravis-0.8-0.dll"))
        glib = C.CDLL(str(BIN / "libglib-2.0-0.dll"))
        gobj = C.CDLL(str(BIN / "libgobject-2.0-0.dll"))
        free_error = bind(glib, "g_error_free", None, P)
        unref = bind(gobj, "g_object_unref", None, P)
        def checked(f, *args):
            err = P()
            result = f(*args, C.byref(err))
            if err:
                try:
                    msg = C.cast(err, C.POINTER(GError)).contents.message
                    raise RuntimeError(f"{f.__name__}: {msg.decode(errors='replace')}")
                finally:
                    free_error(err)
            return result
        new = bind(arv, "arv_camera_new", P, S, E)
        packet = bind(arv, "arv_camera_gv_set_packet_size", None, P, I, E)
        set_string = bind(arv, "arv_camera_set_string", None, P, S, S, E)
        get_string = bind(arv, "arv_camera_get_string", S, P, S, E)
        get_int = bind(arv, "arv_camera_get_integer", C.c_int64, P, S, E)
        set_int = bind(arv, "arv_camera_set_integer", None, P, S, C.c_int64, E)
        int_bounds = bind(arv, "arv_camera_get_integer_bounds", None, P, S, C.POINTER(C.c_int64), C.POINTER(C.c_int64), E)
        get_bool = bind(arv, "arv_camera_get_boolean", I, P, S, E)
        set_bool = bind(arv, "arv_camera_set_boolean", None, P, S, I, E)
        payload = bind(arv, "arv_camera_get_payload", U, P, E)
        create = bind(arv, "arv_camera_create_stream", P, P, P, P, E)
        allocate = bind(arv, "arv_buffer_new_allocate", P, C.c_size_t)
        push = bind(arv, "arv_stream_push_buffer", None, P, P)
        pop = bind(arv, "arv_stream_timeout_pop_buffer", P, P, C.c_uint64)
        status = bind(arv, "arv_buffer_get_status", I, P)
        width = bind(arv, "arv_buffer_get_image_width", I, P)
        height = bind(arv, "arv_buffer_get_image_height", I, P)
        data = bind(arv, "arv_buffer_get_image_data", P, P, C.POINTER(C.c_size_t))
        start = bind(arv, "arv_camera_start_acquisition", None, P, E)
        stop = bind(arv, "arv_camera_stop_acquisition", None, P, E)
        cam = stream = None
        started = False
        try:
            print("Opening camera...", flush=True)
            cam = checked(new, CAMERA)
            if not cam:
                raise RuntimeError("Camera not found")
            checked(packet, cam, 1500)
            for name, value in [(b"AcquisitionMode", b"Continuous"), (b"TriggerMode", b"Off"), (b"PixelFormat", b"Mono8")]:
                if checked(get_string, cam, name) != value:
                    checked(set_string, cam, name, value)
            size = checked(payload, cam)
            print(f"Payload: {size} bytes; packet size requested: 1500", flush=True)
            stream = checked(create, cam, None, None)
            if not stream:
                raise RuntimeError("Stream creation failed")
            for _ in range(50):
                buf = allocate(size)
                if not buf:
                    raise MemoryError("Buffer allocation failed")
                push(stream, buf)
            checked(start, cam)
            started = True
            print("Acquisition started. Q/Escape to stop.", flush=True)
            app = QApplication.instance() or QApplication([])
            window = QWidget()
            window.setWindowTitle("Imperx Simple Viewer v0.5")
            window.resize(1050, 850)
            preview = QLabel("Waiting for image...")
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            preview.setMinimumSize(320, 240)
            preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            info = QLabel("Acquisition started")
            start_button = QPushButton("Start")
            stop_button = QPushButton("Stop")
            close_button = QPushButton("Close")
            start_button.setEnabled(False)
            buttons = QHBoxLayout()
            for button in (start_button, stop_button, close_button):
                buttons.addWidget(button)
            layout = QVBoxLayout(window)
            layout.addWidget(preview, 1)
            layout.addWidget(info)
            layout.addLayout(buttons)
            controls = QGroupBox("Exposure")
            form = QFormLayout(controls)
            layout.insertWidget(1, controls)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(1, 100)
            spin = QSpinBox()
            spin.setRange(1, 100)
            spin.setSuffix(" ms")
            spin.setKeyboardTracking(False)
            row = QHBoxLayout()
            row.addWidget(slider, 1)
            row.addWidget(spin)
            form.addRow("Exposure time", row)
            actual_label = QLabel("Actual exposure: reading...")
            feedback = QLabel("")
            feedback.setWordWrap(True)
            form.addRow(actual_label)
            form.addRow(feedback)
            pending = QTimer(window)
            pending.setSingleShot(True)
            pending.setInterval(180)

            def read(feature):
                return checked(get_int, cam, feature)

            def write(feature, value):
                checked(set_int, cam, feature, int(value))

            def bounds(feature):
                lo, hi = C.c_int64(), C.c_int64()
                checked(int_bounds, cam, feature, C.byref(lo), C.byref(hi))
                return lo.value, hi.value

            def refresh_actual():
                try:
                    actual = read(b"CurrentExposure")
                    actual_label.setText(f"Actual exposure: {actual/1000:.2f} ms")
                except Exception as exc:
                    actual_label.setText(f"Exposure readback unavailable: {exc}")

            def drain():
                for _ in range(50):
                    buf = pop(stream, 1)
                    if not buf:
                        break
                    push(stream, buf)

            def configure_exposure(target):
                # BOBCAT exposure and frame period are in microseconds.
                if checked(get_bool, cam, b"AecEnable"):
                    checked(set_bool, cam, b"AecEnable", 0)
                if checked(get_string, cam, b"ExposureMode") != b"Timed":
                    checked(set_string, cam, b"ExposureMode", b"Timed")
                # Restore natural frame timing for short exposures when possible.
                # Lower exposure before shortening an existing frame period.
                lo, hi = bounds(b"ExposureTimeRaw")
                if lo <= target <= hi and target <= read(b"MaxExposure"):
                    write(b"ExposureTimeRaw", target)
                if checked(get_bool, cam, b"ProgFrameTimeEnable"):
                    checked(set_bool, cam, b"ProgFrameTimeEnable", 0)
                limit = min(bounds(b"ExposureTimeRaw")[1], read(b"MaxExposure"))
                if target > limit:
                    # Add headroom for the shutter/frame timing overhead.
                    if checked(get_bool, cam, b"ConstantFrameRate"):
                        checked(set_bool, cam, b"ConstantFrameRate", 0)
                    checked(set_bool, cam, b"ProgFrameTimeEnable", 1)
                    lo, hi = bounds(b"ProgFrameTimeAbs")
                    period = max(lo, target + 5000)
                    for _ in range(5):
                        if period > hi:
                            raise RuntimeError("Requested exposure exceeds camera frame-period limit")
                        write(b"ProgFrameTimeAbs", period)
                        limit = min(bounds(b"ExposureTimeRaw")[1], read(b"MaxExposure"))
                        if target <= limit:
                            break
                        period += max(5000, target - limit + 1000)
                    else:
                        raise RuntimeError(f"Camera exposure limit remains {limit/1000:.2f} ms")
                lo, hi = bounds(b"ExposureTimeRaw")
                if not lo <= target <= hi:
                    raise RuntimeError(f"Camera exposure bounds: {lo/1000:.2f}–{hi/1000:.2f} ms")
                write(b"ExposureTimeRaw", target)
                return read(b"ExposureTimeRaw")

            def apply_exposure():
                nonlocal started, t0, count, failures
                target = spin.value() * 1000
                was_running = started
                timer.stop()
                try:
                    # Stop/restart internally because legacy timing registers
                    # may be locked during acquisition.
                    if was_running:
                        checked(stop, cam)
                        started = False
                        drain()
                    actual = configure_exposure(target)
                    feedback.setText(f"Requested {target/1000:g} ms; register {actual/1000:.2f} ms")
                    print(f"Exposure requested={target} us, register={actual} us, max={read(b'MaxExposure')} us", flush=True)
                except Exception as exc:
                    feedback.setText(f"Exposure change failed: {exc}")
                    print(feedback.text(), flush=True)
                finally:
                    if was_running:
                        try:
                            if not started:
                                drain()
                                checked(start, cam)
                                started = True
                            count = failures = 0
                            t0 = time.monotonic()
                            timer.start(20)
                        except Exception as exc:
                            feedback.setText(f"Could not restart: {exc}")
                            start_button.setEnabled(True)
                            stop_button.setEnabled(False)
                    refresh_actual()

            def change(value, other):
                other.blockSignals(True)
                other.setValue(value)
                other.blockSignals(False)
                pending.start()

            try:
                initial = max(1, min(100, round(read(b"CurrentExposure") / 1000)))
            except Exception:
                initial = 10
            slider.setValue(initial)
            spin.setValue(initial)
            slider.valueChanged.connect(lambda value: change(value, spin))
            spin.valueChanged.connect(lambda value: change(value, slider))
            pending.timeout.connect(apply_exposure)
            read_timer = QTimer(window)
            read_timer.timeout.connect(refresh_actual)
            read_timer.start(500)
            refresh_actual()
            timer = QTimer(window)
            t0 = time.monotonic()
            count = failures = total = 0

            def tick():
                nonlocal count, failures, total, t0
                try:
                    # Short timeout keeps Qt responsive. Drain up to 8 buffers
                    # per tick, rendering only the newest complete frame.
                    latest = None
                    for _ in range(8):
                        buf = pop(stream, 1)
                        if not buf:
                            break
                        try:
                            if status(buf) == 0:
                                w, h = width(buf), height(buf)
                                n = C.c_size_t()
                                ptr = data(buf, C.byref(n))
                                if not ptr or n.value != w*h:
                                    raise RuntimeError("Unexpected Mono8 payload")
                                raw = C.string_at(ptr, n.value)
                                latest = QImage(raw, w, h, w, QImage.Format.Format_Grayscale8).copy()
                                count += 1
                                total += 1
                            else:
                                failures += 1
                        finally:
                            push(stream, buf)
                    if latest is not None:
                        preview.setPixmap(QPixmap.fromImage(latest).scaled(
                            preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation))
                    elapsed = time.monotonic() - t0
                    if elapsed >= 2:
                        info.setText(f"Received FPS: {count/elapsed:.2f} | Failed buffers: {failures} | Frames: {total}")
                        count = failures = 0
                        t0 = time.monotonic()
                except Exception as exc:
                    timer.stop()
                    info.setText(str(exc))
                    print(exc, flush=True)

            def pause():
                nonlocal started
                timer.stop()
                try:
                    if started:
                        checked(stop, cam)
                        started = False
                    info.setText("Stopped")
                    start_button.setEnabled(True)
                    stop_button.setEnabled(False)
                except Exception as exc:
                    info.setText(str(exc))

            def resume():
                nonlocal started, t0, count, failures
                try:
                    if not started:
                        # Discard stale frames remaining from previous acquisition.
                        for _ in range(50):
                            buf = pop(stream, 1)
                            if not buf:
                                break
                            push(stream, buf)
                        checked(start, cam)
                        started = True
                    count = failures = 0
                    t0 = time.monotonic()
                    timer.start(20)
                    start_button.setEnabled(False)
                    stop_button.setEnabled(True)
                    info.setText("Acquiring...")
                except Exception as exc:
                    info.setText(str(exc))

            timer.timeout.connect(tick)
            start_button.clicked.connect(resume)
            stop_button.clicked.connect(pause)
            close_button.clicked.connect(window.close)
            shortcuts = [QShortcut(QKeySequence(key), window) for key in ("Escape", "Q")]
            for shortcut in shortcuts:
                shortcut.activated.connect(window.close)
            app.aboutToQuit.connect(timer.stop)
            app.aboutToQuit.connect(pending.stop)
            app.aboutToQuit.connect(read_timer.stop)
            window.show()
            timer.start(20)
            app.exec()
            timer.stop()
        finally:
            try:
                if started:
                    checked(stop, cam)
            finally:
                if stream:
                    unref(stream)
                if cam:
                    unref(cam)
    finally:
        dll_dir.close()

if __name__ == "__main__":
    main()
