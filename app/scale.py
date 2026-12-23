"""Icons at any size, smoothly: Tk alone only scales by whole numbers. Uses GDI+, part of Windows."""
import ctypes, struct, zlib

ARGB, BICUBIC, HALF_PIXEL = 0x26200A, 7, 2
_gdi = []


def _start():
    if not _gdi:
        g = ctypes.WinDLL("gdiplus")
        g.GdipCreateBitmapFromScan0.argtypes = [ctypes.c_int] * 4 + [ctypes.c_void_p] * 2
        g.GdipDrawImageRectI.argtypes = [ctypes.c_void_p] * 2 + [ctypes.c_int] * 4
        g.GdipSetInterpolationMode.argtypes = g.GdipSetPixelOffsetMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
        g.GdipCreateBitmapFromFile.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p]
        g.GdipGetImageGraphicsContext.argtypes = [ctypes.c_void_p] * 2
        g.GdipDeleteGraphics.argtypes = g.GdipDisposeImage.argtypes = [ctypes.c_void_p]
        startup = (ctypes.c_void_p * 3)(1)                              # GdiplusStartupInput: version 1
        if g.GdiplusStartup(ctypes.byref(ctypes.c_void_p()), startup, None):
            raise OSError("GDI+ did not start")
        _gdi.append(g)
    return _gdi[0]


def scaled_png(path, n):
    """The image file as PNG data of n x n pixels, or None if it cannot be read."""
    try:
        g = _start()
    except OSError:
        return None
    src, dst, ctx = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    buf = (ctypes.c_ubyte * (n * n * 4))()
    try:
        if (g.GdipCreateBitmapFromFile(path, ctypes.byref(src))
                or g.GdipCreateBitmapFromScan0(n, n, n * 4, ARGB, buf, ctypes.byref(dst))
                or g.GdipGetImageGraphicsContext(dst, ctypes.byref(ctx))):
            return None
        g.GdipSetInterpolationMode(ctx, BICUBIC)
        g.GdipSetPixelOffsetMode(ctx, HALF_PIXEL)
        if g.GdipDrawImageRectI(ctx, src, 0, 0, n, n):
            return None
    finally:
        if ctx:
            g.GdipDeleteGraphics(ctx)
        for im in (dst, src):
            if im:
                g.GdipDisposeImage(im)
    px = bytearray(buf)
    px[0::4], px[2::4] = px[2::4], px[0::4]                            # BGRA -> RGBA
    rows = b"".join(b"\0" + px[i:i + n * 4] for i in range(0, len(px), n * 4))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b""))
