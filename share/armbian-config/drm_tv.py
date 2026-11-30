"""Read the TV mode enum for one DRM connector using libdrm's public ABI."""
import ctypes as c
import os

class Properties(c.Structure):
    _fields_ = [("count", c.c_uint32), ("ids", c.POINTER(c.c_uint32)), ("values", c.POINTER(c.c_uint64))]

class Enum(c.Structure):
    _fields_ = [("value", c.c_uint64), ("name", c.c_char * 32)]

class Property(c.Structure):
    _fields_ = [("id", c.c_uint32), ("flags", c.c_uint32), ("name", c.c_char * 32),
                ("count_values", c.c_int), ("values", c.POINTER(c.c_uint64)),
                ("count_enums", c.c_int), ("enums", c.POINTER(Enum)),
                ("count_blobs", c.c_int), ("blobs", c.POINTER(c.c_uint32))]

def standard(card, connector):
    drm = c.CDLL("libdrm.so.2")
    drm.drmModeObjectGetProperties.argtypes = [c.c_int, c.c_uint32, c.c_uint32]
    drm.drmModeObjectGetProperties.restype = c.POINTER(Properties)
    drm.drmModeFreeObjectProperties.argtypes = [c.POINTER(Properties)]
    drm.drmModeGetProperty.argtypes = [c.c_int, c.c_uint32]
    drm.drmModeGetProperty.restype = c.POINTER(Property)
    drm.drmModeFreeProperty.argtypes = [c.POINTER(Property)]
    fd = os.open(card, os.O_RDONLY | os.O_CLOEXEC)
    try:
        props = drm.drmModeObjectGetProperties(fd, connector, 0xc0c0c0c0)  # DRM_MODE_OBJECT_CONNECTOR
        if not props:
            return None
        try:
            for index in range(props.contents.count):
                item = drm.drmModeGetProperty(fd, props.contents.ids[index])
                if not item:
                    continue
                try:
                    if item.contents.name == b"TV mode":
                        for n in range(item.contents.count_enums):
                            entry = item.contents.enums[n]
                            if entry.value == props.contents.values[index]:
                                return entry.name.decode("ascii")
                finally:
                    drm.drmModeFreeProperty(item)
        finally:
            drm.drmModeFreeObjectProperties(props)
    finally:
        os.close(fd)
    return None
