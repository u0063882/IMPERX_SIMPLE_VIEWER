"""Aravis 0.8 / Windows PySide6 viewer v0.4 (Mono8 only).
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
            window.setWindowTitle("Imperx Simple Viewer v0.4")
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
            controls = QGroupBox("Manual camera controls")
            form = QFormLayout(controls)
            layout.insertWidget(1, controls)
            feedback = QLabel("")
            feedback.setWordWrap(True)
            form.addRow(feedback)
            entries = {}
            def refresh():
                for feature, (slider, spin) in entries.items():
                    try:
                        lo, hi = C.c_int64(), C.c_int64()
                        checked(int_bounds, cam, feature, C.byref(lo), C.byref(hi))
                        value = checked(get_int, cam, feature)
                        low = max(-2147483648, lo.value)
                        high = min(2147483647, hi.value)
                        if high < low or not low <= value <= high:
                            raise ValueError("Invalid or unsupported integer range")
                        for widget in (slider, spin):
                            widget.blockSignals(True)
                            widget.setRange(low, high)
                            widget.setValue(value)
                            widget.blockSignals(False)
                            widget.setEnabled(True)
                    except Exception as exc:
                        slider.setEnabled(False)
                        spin.setEnabled(False)
                        print(f"{feature.decode()}: {exc}", flush=True)
                for feature, box in switches.items():
                    try:
                        box.blockSignals(True)
                        box.setChecked(bool(checked(get_bool, cam, feature)))
                        box.setEnabled(True)
                    except Exception as exc:
                        box.setEnabled(False)
                        print(exc, flush=True)
                    finally:
                        box.blockSignals(False)
                try:
                    vals = [f"{key.decode()}: {checked(get_int, cam, key)}"
                            for key in (b"CurrentExposure", b"MaxExposure", b"CurrentFrameRate")]
                    readback.setText(" | ".join(vals))
                except Exception as exc:
                    readback.setText(str(exc))

            def apply_integer(feature, value):
                try:
                    checked(set_int, cam, feature, value)
                    actual = checked(get_int, cam, feature)
                    feedback.setText(f"{feature.decode()} = {actual}")
                except Exception as exc:
                    feedback.setText(str(exc) + " (try stopping acquisition first)")
                refresh()

            for feature, label in ((b"ExposureTimeRaw", "Exposure (raw)"),
                                   (b"GainRaw", "Gain (raw)"),
                                   (b"ProgFrameTimeAbs", "Frame period (camera units)")):
                slider = QSlider(Qt.Orientation.Horizontal)
                spin = QSpinBox()
                spin.setKeyboardTracking(False)
                row = QHBoxLayout()
                row.addWidget(slider, 1)
                row.addWidget(spin)
                form.addRow(label, row)
                entries[feature] = (slider, spin)
                slider.valueChanged.connect(spin.setValue)
                slider.sliderReleased.connect(lambda f=feature, s=slider: apply_integer(f, s.value()))
                # Numerical edits commit on Enter or loss of focus.
                spin.editingFinished.connect(lambda f=feature, s=spin: apply_integer(f, s.value()))
                spin.valueChanged.connect(slider.setValue)
            switches = {}
            for feature, label in ((b"ProgFrameTimeEnable", "Enable programmable frame period"),):
                box = QCheckBox(label)
                switches[feature] = box
                form.addRow(box)
                def apply_switch(value, f=feature):
                    try:
                        checked(set_bool, cam, f, int(value))
                        feedback.setText(f"{f.decode()} = {value}")
                    except Exception as exc:
                        feedback.setText(str(exc) + " (try stopping acquisition first)")
                    refresh()
                box.toggled.connect(apply_switch)
            readback = QLabel("")
            readback.setWordWrap(True)
            form.addRow("Camera readback", readback)
            refresh_button = QPushButton("Refresh settings")
            refresh_button.clicked.connect(refresh)
            form.addRow(refresh_button)
            refresh()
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
