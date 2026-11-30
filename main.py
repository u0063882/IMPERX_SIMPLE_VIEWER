"""Aravis 0.8 / Windows PySide6 viewer v1.0.1 (Mono12 preferred, Mono8 fallback).
Run from VS Code with camera_viewer interpreter. Q/Escape closes preview.
No camera settings are saved to nonvolatile memory.
"""
import ctypes as C
import os
import sys
import logging
from pathlib import Path
import time
import io
import cv2
from datetime import datetime
import numpy as np
import tifffile

from PySide6.QtCore import Qt, QTimer, QStandardPaths, QSettings, Signal
from PySide6.QtGui import QImage, QPixmap, QShortcut, QKeySequence, QPainter, QColor
from PySide6.QtWidgets import QApplication, QWidget, QLabel, QPushButton, QVBoxLayout, QHBoxLayout, QSizePolicy, QSlider, QSpinBox, QGroupBox, QFormLayout, QCheckBox, QFileDialog, QMessageBox, QLineEdit, QComboBox, QInputDialog, QScrollArea, QSplitter, QGridLayout

BIN = (Path(sys._MEIPASS) / "aravis" if getattr(sys, "frozen", False)
       else Path(os.environ.get("ARAVIS_BIN", r"C:\msys64\ucrt64\bin")))
LOG_PATH = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ImperxViewer" / "viewer.log"
P = C.c_void_p
I = C.c_int
U = C.c_uint
S = C.c_char_p
E = C.POINTER(P)

class ResizableLabel(QLabel):
    """Notify the viewer when the available display area changes."""
    resized = Signal()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()


class GError(C.Structure):
    _fields_ = [("domain", U), ("code", I), ("message", S)]

def bind(lib, name, result, *args):
    f = getattr(lib, name)
    f.restype = result
    f.argtypes = args
    return f

def main():
    app = QApplication.instance() or QApplication([])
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
        update_devices = bind(arv, "arv_update_device_list", None)
        get_count = bind(arv, "arv_get_n_devices", U)
        get_id = bind(arv, "arv_get_device_id", S, U)
        get_vendor = bind(arv, "arv_get_device_vendor", S, U)
        get_address = bind(arv, "arv_get_device_address", S, U)

        def connect_camera():
            while True:
                try:
                    devices = []
                    for attempt in range(3):
                        update_devices()
                        devices = []
                        for i in range(get_count()):
                            identifier = get_id(i)
                            vendor = (get_vendor(i) or b"").decode(errors="replace")
                            address = (get_address(i) or b"").decode(errors="replace")
                            logging.info("Discovery: id=%r vendor=%s address=%s", identifier, vendor, address)
                            if identifier and "imperx" in vendor.lower():
                                devices.append((bytes(identifier), address))
                        if devices:
                            break
                        time.sleep(0.35)
                    if not devices:
                        raise RuntimeError("No Imperx camera detected.")
                    if len(devices) > 1:
                        labels = [f"{identifier.decode(errors='replace')} ({address})" for identifier, address in devices]
                        choice, ok = QInputDialog.getItem(None, "Select camera", "Detected Imperx cameras:", labels, 0, False)
                        if not ok:
                            return None, None
                        identifier, address = devices[labels.index(choice)]
                    else:
                        identifier, address = devices[0]
                    camera = checked(new, identifier)
                    if not camera:
                        raise RuntimeError("Camera could not be opened.")
                    logging.info("Connected to %r at %s", identifier, address)
                    return camera, identifier.decode(errors="replace")
                except Exception as exc:
                    logging.exception("Camera connection failed")
                    answer = QMessageBox.warning(None, "Camera not connected",
                        f"{exc}\n\nCheck camera power, Ethernet, IP configuration and firewall. Close other camera applications.\n\nDiagnostic log: {LOG_PATH}",
                        QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Cancel,
                        QMessageBox.StandardButton.Retry)
                    if answer != QMessageBox.StandardButton.Retry:
                        return None, None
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
            cam, camera_name = connect_camera()
            if not cam:
                return False
            checked(packet, cam, 1500)
            for name, value in [(b"AcquisitionMode", b"Continuous"), (b"TriggerMode", b"Off")]:
                if checked(get_string, cam, name) != value:
                    checked(set_string, cam, name, value)
            for pixel_format, bits in ((b"Mono12", 12), (b"Mono10", 10), (b"Mono8", 8)):
                try:
                    checked(set_string, cam, b"PixelFormat", pixel_format)
                    if checked(get_string, cam, b"PixelFormat") == pixel_format:
                        break
                except Exception as exc:
                    print(f"{pixel_format.decode()}: {exc}", flush=True)
            else:
                raise RuntimeError("No supported monochrome pixel format")
            full_scale = (1 << bits) - 1
            bytes_per_pixel = 1 if bits == 8 else 2
            # GVSP pixel byte order is independent of register byte order.
            # Read the stream-specific flag on this legacy camera.
            big_endian = False
            if bits > 8:
                try:
                    big_endian = bool(checked(get_bool, cam, b"GevSCPSBigEndian"))
                except Exception as exc:
                    print(f"Pixel byte order unavailable; assuming little endian: {exc}", flush=True)
            dtype = np.dtype("u1" if bits == 8 else (">u2" if big_endian else "<u2"))
            print(f"Pixel format: {pixel_format.decode()}, dtype: {dtype}", flush=True)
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
            window = QWidget()
            window.setWindowTitle("Imperx Simple Viewer v1.0.1")
            screen = app.primaryScreen().availableGeometry()
            window.resize(min(1200, screen.width()), min(800, screen.height()))
            preview = ResizableLabel("Waiting for image...")
            preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
            preview.setMinimumSize(120, 90)
            preview.setStyleSheet('background: #20252b; color: white;')
            preview.setMargin(0)
            preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            info = QLabel("Acquisition started")
            start_button = QPushButton("Start")
            stop_button = QPushButton("Stop")
            close_button = QPushButton("Close")
            reconnect_button = QPushButton("Reconnect")
            reconnect_requested = False
            save_button = QPushButton("Save image")
            save_button.setEnabled(False)
            start_button.setEnabled(False)
            buttons = QGridLayout()
            for i, button in enumerate((start_button, stop_button, save_button, reconnect_button, close_button)):
                buttons.addWidget(button, i // 2, i % 2)
            layout = QVBoxLayout(window)
            connection_status = QLabel(f"Connected: {camera_name}")
            connection_status.setWordWrap(True)
            info.setWordWrap(True)
            layout.addWidget(connection_status)
            splitter = QSplitter(Qt.Orientation.Horizontal)
            splitter.setChildrenCollapsible(False)
            layout.addWidget(splitter, 1)
            splitter.addWidget(preview)

            # Keep controls independent of the image area. On short screens,
            # only the controls scroll; the live image remains visible.
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            scroll.setMinimumWidth(270)
            panel = QWidget()
            panel_layout = QVBoxLayout(panel)
            panel_layout.setContentsMargins(6, 6, 6, 6)
            scroll.setWidget(panel)
            splitter.addWidget(scroll)
            splitter.setStretchFactor(0, 1)
            splitter.setStretchFactor(1, 0)
            splitter.setSizes([max(120, window.width() - 350), 350])
            layout.addWidget(info)
            controls = QGroupBox("Exposure")
            form = QFormLayout(controls)
            panel_layout.addWidget(controls)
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
            panel_layout.addWidget(quality)
            histogram = ResizableLabel()
            histogram.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            histogram.setMinimumHeight(100)
            histogram.setMaximumHeight(100)
            quality_layout.addWidget(histogram)
            quality_layout.addWidget(QLabel(f"Acquisition: {pixel_format.decode()} | storage: uint{bytes_per_pixel*8}"))
            saturation = QLabel("Saturated pixels: —")
            highlight = QCheckBox("Highlight saturated pixels in red")
            quality_layout.addWidget(saturation)
            quality_layout.addWidget(highlight)
            last_histogram = 0.0

            def render_frame():
                if last_frame is None:
                    return
                if preview.contentsRect().isEmpty():
                    return
                h, w = last_frame.shape
                display = (last_frame.astype(np.uint32) * 255 // full_scale).astype(np.uint8)
                if highlight.isChecked():
                    rgb = np.repeat(display[:, :, None], 3, axis=2)
                    rgb[last_frame == full_scale] = (255, 0, 0)
                    image = QImage(rgb.tobytes(), w, h, 3*w, QImage.Format.Format_RGB888).copy()
                else:
                    image = QImage(display.tobytes(), w, h, w, QImage.Format.Format_Grayscale8).copy()
                preview.setPixmap(QPixmap.fromImage(image).scaled(
                    preview.contentsRect().size(), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))

            def render_histogram():
                if last_frame is None:
                    return
                counts = np.bincount((last_frame.astype(np.uint32) * 255 // full_scale).ravel(), minlength=256)
                saturation.setText(f"Saturated pixels ({full_scale}): {100*np.count_nonzero(last_frame == full_scale)/last_frame.size:.2f}%")
                w, h = max(1, histogram.contentsRect().width()), 100
                if w < 80:
                    return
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
                    painter.drawText(w//2-10, h-3, str((full_scale+1)//2))
                    painter.drawText(right-38, h-3, str(full_scale))
                finally:
                    painter.end()
                histogram.setPixmap(canvas)

            # Refresh even when acquisition is stopped. Debounce interactive
            # resizing and maximize/restore to avoid repeated expensive renders.
            resize_timer = QTimer(window)
            resize_timer.setSingleShot(True)
            resize_timer.setInterval(60)

            def refresh_display_size():
                render_frame()
                render_histogram()

            resize_timer.timeout.connect(refresh_display_size)
            preview.resized.connect(lambda: resize_timer.start())
            histogram.resized.connect(lambda: resize_timer.start())

            settings = QSettings("ImperxSimpleViewer", "Viewer")
            downloads = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
            default_folder = Path(downloads) if downloads else Path.home() / "Downloads"
            remembered = Path(str(settings.value("save_folder", str(default_folder))))
            save_folder = remembered if remembered.is_dir() else default_folder
            save_group = QGroupBox("Image saving")
            save_form = QFormLayout(save_group)
            panel_layout.addWidget(save_group)
            folder_label = QLineEdit(str(save_folder))
            folder_label.setReadOnly(True)
            browse = QPushButton("Browse...")
            folder_row = QHBoxLayout()
            folder_row.addWidget(folder_label, 1)
            folder_row.addWidget(browse)
            save_form.addRow("Folder", folder_row)
            name_edit = QLineEdit()
            name_edit.setPlaceholderText("Automatic date/time filename")
            save_form.addRow("Filename (optional)", name_edit)
            file_format = QComboBox()
            file_format.addItems(["PNG (.png)", "TIFF (.tif)"])
            save_form.addRow("Format", file_format)
            save_status = QLabel("Existing images are never overwritten.")
            save_status.setWordWrap(True)
            save_form.addRow(save_status)

            panel_layout.addLayout(buttons)
            panel_layout.addStretch(1)
            for form_layout in (form, save_form):
                form_layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
                form_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            highlight.setText("Highlight saturation in red")
            folder_label.setMinimumWidth(0)
            folder_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

            def choose_folder():
                nonlocal save_folder
                chosen = QFileDialog.getExistingDirectory(window, "Choose image saving folder", str(save_folder))
                if chosen:
                    save_folder = Path(chosen)
                    folder_label.setText(str(save_folder))
                    settings.setValue("save_folder", str(save_folder))

            browse.clicked.connect(choose_folder)

            def save_image():
                if last_frame is None:
                    return
                frame = last_frame.copy()
                suffix = ".png" if file_format.currentIndex() == 0 else ".tif"
                stem = name_edit.text().strip()
                if not stem:
                    stem = "Imperx_" + datetime.now().strftime("%Y%m%d_%H%M%S")
                if Path(stem).suffix.lower() in (".png", ".tif", ".tiff"):
                    stem = stem.rsplit(".", 1)[0]
                reserved = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
                reserved.update(prefix + str(k) for prefix in ("COM", "LPT") for k in range(1, 10))
                if (not stem or stem in (".", "..") or stem.endswith((".", " "))
                        or any(ch in stem for ch in '<>:"/\\|?*')
                        or any(ord(ch) < 32 for ch in stem)
                        or stem.split(".")[0].upper() in reserved):
                    QMessageBox.warning(window, "Invalid filename", "Enter a valid filename without a folder path.")
                    return
                try:
                    save_folder.mkdir(parents=True, exist_ok=True)
                    # Preserve native sample values, including all 12 bits.
                    if suffix == ".tif":
                        encoded = io.BytesIO()
                        tifffile.imwrite(encoded, frame, photometric="minisblack")
                        contents = encoded.getvalue()
                    else:
                        ok, encoded = cv2.imencode(".png", frame)
                        if not ok:
                            raise IOError("PNG writer failed")
                        contents = encoded.tobytes()
                    index = 0
                    while True:
                        tail = "" if index == 0 else f"_{index:03d}"
                        path = save_folder / (stem + tail + suffix)
                        try:
                            output = path.open("xb")
                        except FileExistsError:
                            index += 1
                            continue
                        try:
                            with output:
                                output.write(contents)
                        except Exception:
                            path.unlink(missing_ok=True)
                            raise
                        break
                    save_status.setText(f"Saved: {path.name}")
                    print(f"Saved {path} ({frame.dtype}, range {frame.min()}–{frame.max()})", flush=True)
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

            last_received = time.monotonic()

            def tick():
                nonlocal count, failures, total, t0, last_frame, last_histogram, last_received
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
                                if not ptr or n.value != w*h*bytes_per_pixel:
                                    raise RuntimeError(f"Unexpected {pixel_format.decode()} payload: {n.value} bytes")
                                raw = C.string_at(ptr, n.value)
                                latest = np.frombuffer(raw, dtype=dtype).reshape(h, w).astype(np.uint8 if bits == 8 else np.uint16, copy=False)
                                if int(latest.max()) > full_scale:
                                    raise RuntimeError("Pixel values exceed format range; verify camera pixel byte order / bit shift")
                                count += 1
                                total += 1
                            else:
                                failures += 1
                        finally:
                            push(stream, buf)
                    if latest is not None:
                        last_received = time.monotonic()
                        connection_status.setText(f"Streaming: {camera_name}")
                        last_frame = latest
                        save_button.setEnabled(True)
                        render_frame()
                        now = time.monotonic()
                        if now - last_histogram >= 0.25:
                            render_histogram()
                            last_histogram = now
                    if time.monotonic() - last_received > 3:
                        connection_status.setText("No frames received — check Ethernet/firewall or reconnect")
                    elapsed = time.monotonic() - t0
                    if elapsed >= 2:
                        info.setText(f"Received FPS: {count/elapsed:.2f} | Failed buffers: {failures} | Frames: {total}")
                        count = failures = 0
                        t0 = time.monotonic()
                except Exception as exc:
                    timer.stop()
                    connection_status.setText("Streaming error — reconnect camera")
                    info.setText(str(exc))
                    logging.exception("Streaming error")

            def pause():
                nonlocal started
                timer.stop()
                try:
                    if started:
                        checked(stop, cam)
                        started = False
                    connection_status.setText(f"Connected (stopped): {camera_name}")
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
            def reconnect():
                nonlocal reconnect_requested
                reconnect_requested = True
                window.close()
            reconnect_button.clicked.connect(reconnect)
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
            pending.stop()
            read_timer.stop()
            resize_timer.stop()
            window.deleteLater()
            app.processEvents()
            return reconnect_requested
        finally:
            try:
                if started:
                    try:
                        checked(stop, cam)
                    except Exception:
                        logging.exception("Camera stop failed during cleanup")
            finally:
                if stream:
                    unref(stream)
                if cam:
                    unref(cam)
    finally:
        dll_dir.close()

if __name__ == "__main__":
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=str(LOG_PATH), level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
    logging.info("Viewer v1.0.1 startup; DLL directory: %s", BIN)
    if sys.stdout is None or sys.stderr is None:
        class LogStream:
            def write(self, text):
                if text.strip():
                    logging.info("%s", text.strip())
            def flush(self):
                pass
        if sys.stdout is None:
            sys.stdout = LogStream()
        if sys.stderr is None:
            sys.stderr = LogStream()
    app = QApplication.instance() or QApplication([])
    try:
        while main():
            logging.info("Reconnection requested")
    except Exception as exc:
        logging.exception("Viewer failed")
        QMessageBox.critical(None, "Imperx Viewer", f"{exc}\n\nDiagnostic log: {LOG_PATH}")
