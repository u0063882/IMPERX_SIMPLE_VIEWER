"""Aravis 0.8 / Windows native streaming smoke test (Mono8 only).
Run from VS Code with camera_viewer interpreter. Q/Escape closes preview.
No camera settings are saved to nonvolatile memory.
"""
import ctypes as C
import os
from pathlib import Path
import time

import cv2
import numpy as np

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
            window = "Imperx - Aravis live test"
            cv2.namedWindow(window, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(window, 1000, 750)
            cv2.imshow(window, np.zeros((1208, 1608), dtype=np.uint8))
            t0 = time.monotonic()
            count = failures = total = 0
            while True:
                buf = pop(stream, 200_000)
                if buf:
                    try:
                        if status(buf) == 0:
                            w, h = width(buf), height(buf)
                            n = C.c_size_t()
                            ptr = data(buf, C.byref(n))
                            if not ptr or n.value != w*h:
                                raise RuntimeError(f"Unexpected Mono8 payload: {n.value}, {w}x{h}")
                            image = np.frombuffer(C.string_at(ptr, n.value), dtype=np.uint8).reshape(h, w)
                            cv2.imshow(window, image)
                            if total == 0:
                                print(f"First frame: {w} x {h}, Mono8", flush=True)
                            total += 1
                            count += 1
                        else:
                            failures += 1
                    finally:
                        push(stream, buf)
                elapsed = time.monotonic() - t0
                if elapsed >= 2:
                    print(f"FPS: {count/elapsed:.2f}; failed buffers: {failures}", flush=True)
                    count = failures = 0
                    t0 = time.monotonic()
                if cv2.waitKey(1) & 255 in (ord("q"), 27):
                    break
                if cv2.getWindowProperty(window, cv2.WND_PROP_VISIBLE) < 1:
                    break
        finally:
            try:
                if started:
                    checked(stop, cam)
            finally:
                if stream:
                    unref(stream)
                if cam:
                    unref(cam)
                cv2.destroyAllWindows()
    finally:
        dll_dir.close()

if __name__ == "__main__":
    main()
