"""Aravis 0.8 / Windows PySide6 viewer v0.7 (Mono8 only).
Run from VS Code with camera_viewer interpreter. Q/Escape closes preview.
No camera settings are saved to nonvolatile memory.
"""
import ctypes as C
import os
from pathlib import Path
import time
from datetime import datetime
import numpy as np
import tifffile

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap, QShortcut, QKeySequence, QPainter, QColor
from PySide6.QtWidgets import QApplication, QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout, QSizePolicy, QSlider, QSpinBox, QGroupBox, QFormLayout, QCheckBox, QFileDialog, QMessageBox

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
            window.setWindowTitle("Imperx Simple Viewer v0.7")
            window.resize(1050, 850)
            preview = QLabel("Waiting for image...")
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            preview.setMinimumSize(320, 240)
            preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            info = QLabel("Acquisition started")
            start_button = QPushButton("Start")
            stop_button = QPushButton("Stop")
            close_button = QPushButton("Close")
            save_button = QPushButton("Save image")
            save_button.setEnabled(False)
            start_button.setEnabled(False)
            buttons = QHBoxLayout()
            for button in (start_button, stop_button, save_button, close_button):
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
            auto = QCheckBox("Auto exposure")
            form.addRow(auto)
            actual_label = QLabel("Actual exposure: reading...")
            feedback = QLabel("")
            feedback.setWordWrap(True)
            form.addRow(actual_label)
            form.addRow(feedback)
            # Keep original full-resolution data separate from preview overlays.
            last_frame = None
            quality = QGroupBox("Image quality")
            quality_layout = QVBoxLayout(quality)
            layout.insertWidget(1, quality)
            histogram = QLabel()
            histogram.setMinimumHeight(100)
            histogram.setMaximumHeight(100)
            quality_layout.addWidget(histogram)
            saturation = QLabel("Saturated pixels: —")
            highlight = QCheckBox("Highlight saturated pixels in red")
            quality_layout.addWidget(saturation)
            quality_layout.addWidget(highlight)
            last_histogram = 0.0

            def render_frame():
                if last_frame is None:
                    return
                h, w = last_frame.shape
                if highlight.isChecked():
                    rgb = np.repeat(last_frame[:, :, None], 3, axis=2)
                    rgb[last_frame == 255] = (255, 0, 0)
                    image = QImage(rgb.tobytes(), w, h, 3*w, QImage.Format.Format_RGB888).copy()
                else:
                    image = QImage(last_frame.tobytes(), w, h, w, QImage.Format.Format_Grayscale8).copy()
                preview.setPixmap(QPixmap.fromImage(image).scaled(
                    preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))

            def render_histogram():
                if last_frame is None:
                    return
                counts = np.bincount(last_frame.ravel(), minlength=256)
                saturation.setText(f"Saturated pixels (255): {100*counts[255]/last_frame.size:.2f}%")
                w, h = max(320, histogram.width()), 100
                canvas = QPixmap(w, h)
                canvas.fill(QColor("#20252b"))
                painter = QPainter(canvas)
                try:
                    maximum = max(1, int(counts.max()))
                    left, right, bottom = 8, w-8, h-19
                    for k, n in enumerate(counts):
                        x1 = left + k*(right-left)//256
                        x2 = left + (k+1)*(right-left)//256
                        bar = round((bottom-5)*int(n)/maximum)
                        painter.fillRect(x1, bottom-bar, max(1,x2-x1), bar,
                                         QColor("#ef5350" if k == 255 else "#c5cbd2"))
                    painter.setPen(QColor("#dddddd"))
                    painter.drawLine(left, bottom, right, bottom)
                    painter.drawText(left, h-3, "0")
                    painter.drawText(w//2-10, h-3, "128")
                    painter.drawText(right-24, h-3, "255")
                finally:
                    painter.end()
                histogram.setPixmap(canvas)

            def save_image():
                if last_frame is None:
                    return
                # Freeze the selected frame before opening the modal dialog.
                frame = last_frame.copy()
                suggested = "Imperx_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".png"
                filename, selected = QFileDialog.getSaveFileName(
                    window, "Save original image", suggested,
                    "PNG image (*.png);;TIFF image (*.tif *.tiff)")
                if not filename:
                    return
                path = Path(filename)
                if path.suffix.lower() not in (".png", ".tif", ".tiff"):
                    path = path.with_suffix(".tif" if selected.startswith("TIFF") else ".png")
                try:
                    if path.suffix.lower() in (".tif", ".tiff"):
                        tifffile.imwrite(path, frame, photometric="minisblack")
                    else:
                        h, w = frame.shape
                        image = QImage(frame.tobytes(), w, h, w, QImage.Format.Format_Grayscale8).copy()
                        if not image.save(str(path), "PNG"):
                            raise IOError("PNG writer failed")
                    print(f"Saved {path}", flush=True)
                except Exception as exc:
                    QMessageBox.critical(window, "Save failed", str(exc))

            highlight.toggled.connect(lambda _: render_frame())
            save_button.clicked.connect(save_image)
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
                    actual = read(b"CurrentAecExposure" if checked(get_bool, cam, b"AecEnable") else b"CurrentExposure")
                    actual_label.setText(f"Actual exposure: {actual/1000:.2f} ms")
                    if auto.isChecked():
                        for widget in (slider, spin):
                            widget.blockSignals(True)
                            widget.setValue(max(1, min(100, round(actual/1000))))
                            widget.blockSignals(False)
                except Exception as exc:
                    actual_label.setText(f"Exposure readback unavailable: {exc}")

            def drain():
                for _ in range(50):
                    buf = pop(stream, 1)
                    if not buf:
                        break
                    push(stream, buf)

            def configure_exposure(target, automatic=False):
                # The tested BOBCAT registers use microseconds.
                checked(set_bool, cam, b"AecEnable", 0)
                if checked(get_string, cam, b"ExposureMode") != b"Timed":
                    checked(set_string, cam, b"ExposureMode", b"Timed")
                # Use 100 ms as the nominal frame period. Extend only
                # when exposure plus camera overhead needs more time.
                required = 100000 if automatic else target
                old_lo, old_hi = bounds(b"ExposureTimeRaw")
                safe = max(old_lo, min(old_hi, target, read(b"MaxExposure"), 1000))
                write(b"ExposureTimeRaw", safe)
                if checked(get_bool, cam, b"ConstantFrameRate"):
                    checked(set_bool, cam, b"ConstantFrameRate", 0)
                checked(set_bool, cam, b"ProgFrameTimeEnable", 1)
                lo, hi = bounds(b"ProgFrameTimeAbs")
                period = max(lo, 100000)
                for _ in range(6):
                    if period > hi:
                        raise RuntimeError("Requested exposure exceeds camera frame-period limit")
                    write(b"ProgFrameTimeAbs", period)
                    limit = min(bounds(b"ExposureTimeRaw")[1], read(b"MaxExposure"))
                    if required <= limit:
                        break
                    period += max(1000, required - limit + 1000)
                else:
                    raise RuntimeError(f"Camera exposure limit remains {limit/1000:.2f} ms")
                lo, hi = bounds(b"ExposureTimeRaw")
                if not lo <= target <= min(hi, limit):
                    raise RuntimeError(f"Camera exposure limit: {limit/1000:.2f} ms")
                write(b"ExposureTimeRaw", target)
                if automatic:
                    # Only exposure is automatic; retain the existing manual gain.
                    checked(set_bool, cam, b"AgcEnable", 0)
                    amin, amax = bounds(b"AecMin")
                    bmin, bmax = bounds(b"AecMax")
                    low = max(1000, lo, amin)
                    high = min(100000, limit, bmax)
                    if low > min(amax, high) or high < bmin:
                        raise RuntimeError("Camera cannot support requested auto exposure bounds")
                    # Set limits in an order that avoids crossing the old bounds.
                    if low > read(b"AecMax"):
                        write(b"AecMax", high)
                        write(b"AecMin", low)
                    else:
                        write(b"AecMin", low)
                        write(b"AecMax", high)
                    checked(set_bool, cam, b"AecEnable", 1)
                print(f"Frame period={read(b'ProgFrameTimeAbs')} us; max exposure={limit} us; auto={automatic}", flush=True)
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
                    actual = configure_exposure(target, auto.isChecked())
                    feedback.setText("Auto exposure enabled" if auto.isChecked() else f"Requested {target/1000:g} ms; register {actual/1000:.2f} ms")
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
                    try:
                        enabled = bool(checked(get_bool, cam, b"AecEnable"))
                        auto.blockSignals(True)
                        auto.setChecked(enabled)
                        auto.blockSignals(False)
                        slider.setEnabled(not enabled)
                        spin.setEnabled(not enabled)
                    except Exception as exc:
                        print(exc, flush=True)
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
            def toggle_auto(enabled):
                pending.stop()
                slider.setEnabled(not enabled)
                spin.setEnabled(not enabled)
                apply_exposure()
            auto.toggled.connect(toggle_auto)
            read_timer = QTimer(window)
            read_timer.timeout.connect(refresh_actual)
            read_timer.start(500)
            refresh_actual()
            timer = QTimer(window)
            t0 = time.monotonic()
            count = failures = total = 0

            def tick():
                nonlocal count, failures, total, t0, last_frame, last_histogram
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
                                latest = np.frombuffer(raw, dtype=np.uint8).reshape(h, w)
                                count += 1
                                total += 1
                            else:
                                failures += 1
                        finally:
                            push(stream, buf)
                    if latest is not None:
                        last_frame = latest
                        save_button.setEnabled(True)
                        render_frame()
                        now = time.monotonic()
                        if now - last_histogram >= 0.25:
                            render_histogram()
                            last_histogram = now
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
            # Apply nominal 10 Hz timing immediately on launch.
            QTimer.singleShot(0, apply_exposure)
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
