"""Convert composited GIF frames into independently compressed PSP textures."""
from collections import Counter
import struct
import subprocess
import tempfile
import zlib


def gif_timing(path):
    """Read frame delays and NETSCAPE repeat count without trusting filenames."""
    with path.open("rb") as f:
        def read(size):
            data = f.read(size)
            if len(data) != size:
                raise ValueError(f"truncated GIF: {path.name}")
            return data

        def palette(flags):
            if flags & 128:
                read(3 * (2 << (flags & 7)))

        if f.read(6) not in (b"GIF87a", b"GIF89a"):
            return None
        palette(read(7)[4])
        delays = []
        delay, plays = 100, 1
        while True:
            marker = f.read(1)
            if marker in (b";", b""):
                break
            if marker == b"!":
                label = read(1)
                block = read(read(1)[0])
                if not block:
                    continue
                if label == b"\xf9" and len(block) == 4:
                    delay = int.from_bytes(block[1:3], "little") * 10 or 100
                if label == b"\xff" and block in (b"NETSCAPE2.0", b"ANIMEXTS1.0"):
                    loop = read(read(1)[0])
                    if not loop:
                        continue
                    if len(loop) == 3 and loop[0] == 1:
                        repeats = int.from_bytes(loop[1:], "little")
                        plays = repeats + 1 if repeats else 0
            elif marker == b",":
                palette(read(9)[8])
                read(1)  # LZW minimum code size
                delays.append(delay)
                delay = 100
            elif marker == b"\0":
                continue
            else:
                raise ValueError(f"invalid GIF block: {path.name}")
            while True:
                length = read(1)[0]
                if not length:
                    break
                read(length)
        return (delays, plays) if len(delays) > 1 else None


def pillow_tile(image):
    from PIL import Image
    image = image.convert("RGBA")
    image.thumbnail((448, 160), Image.Resampling.LANCZOS)
    tile = Image.new("RGBA", (512, 160))
    tile.paste(image, ((448 - image.width) // 2, (160 - image.height) // 2))
    return tile.tobytes()


FILTERS = ("format=rgba,scale=w='min(448,iw)':h='min(160,ih)':"
           "force_original_aspect_ratio=decrease:flags=lanczos,"
           "pad=448:160:(ow-iw)/2:(oh-ih)/2:color=black@0,"
           "pad=512:160:0:0:color=black@0")


def frames(path, count):
    try:
        from PIL import Image
    except ModuleNotFoundError as exc:
        if exc.name != "PIL":
            raise
    else:
        with Image.open(path) as image:
            for i in range(count):
                image.seek(i)  # Pillow applies the previous frame's disposal.
                yield pillow_tile(image)
        return

    # One FFmpeg process per GIF. Keep the original variable-rate frame count.
    command = ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
               "-f", "gif", "-ignore_loop", "1", "-i", str(path), "-vsync", "0",
               "-vf", FILTERS, "-threads", "1", "-pix_fmt", "rgba", "-f", "rawvideo", "pipe:1"]
    size = 512 * 160 * 4
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=errors) as proc:
        while True:
            data = proc.stdout.read(size)
            if not data:
                break
            if len(data) != size:
                raise ValueError(f"incomplete GIF frame: {path.name}")
            yield data
        if proc.wait():
            errors.seek(0)
            raise ValueError(f"cannot decode {path.name}: {errors.read(256).decode(errors='replace')}")


def rgba4444(rgba):
    return bytes((lo >> 4) | (hi & 240) for lo, hi in zip(rgba[::2], rgba[1::2]))


def reduce_palette(counts):
    """Median cut for composited or scaled frames with more than 256 colors."""
    # Never mix opaque colors with transparent padding or translucent edges.
    boxes = [[c for c in counts if c[3] == 255],
             [c for c in counts if 0 < c[3] < 255],
             [c for c in counts if not c[3]]]
    boxes = [box for box in boxes if box]
    while len(boxes) < 256:
        box = max(boxes, key=len)
        boxes.remove(box)
        ranges = [max(channel) - min(channel) for channel in zip(*box)]
        axis = ranges.index(max(ranges))
        box.sort(key=lambda c: c[axis])
        middle = len(box) // 2
        boxes.extend((box[:middle], box[middle:]))
    palette = bytearray()
    mapping = {}
    for index, box in enumerate(boxes):
        total = sum(counts[c] for c in box)
        for axis in range(4):
            value = sum(c[axis] * counts[c] for c in box)
            palette.append((value + total // 2) // total)
        mapping.update(dict.fromkeys(box, index))
    return palette, mapping


def indexed_frame(rgba):
    """MJG2 stores one RGBA8888 palette followed by a 512-stride T8 texture."""
    # Only the first 448 columns are drawn. The unused 64 columns must not
    # consume a palette slot in a fully opaque 256-color frame.
    # Ignore hidden RGB in transparent pixels.
    pixels = [rgba[i:i + 4] if rgba[i + 3] else bytes(4)
              for row in range(0, len(rgba), 512 * 4)
              for i in range(row, row + 448 * 4, 4)]
    counts = Counter(pixels)
    if len(counts) <= 256:
        palette = b"".join(counts).ljust(1024, b"\0")
        mapping = {color: i for i, color in enumerate(counts)}
    else:
        palette, mapping = reduce_palette(counts)
    indices = bytes(map(mapping.__getitem__, pixels))
    texture = bytearray(512 * 160)
    for y in range(160):
        texture[y * 512:y * 512 + 448] = indices[y * 448:(y + 1) * 448]
    return palette + texture


def encode_animation(path, delays, plays):
    stream = bytearray(struct.pack("<4sII", b"MJG2", len(delays), plays))
    first = None
    count = 0
    for count, rgba in enumerate(frames(path, len(delays)), 1):
        if count > len(delays):
            break
        if first is None:
            first = rgba4444(rgba)
        compressed = zlib.compress(indexed_frame(rgba), 3)
        stream.extend(struct.pack("<II", delays[count - 1], len(compressed)))
        stream.extend(compressed)
        if len(stream) >= 256 * 1024 * 1024:
            raise ValueError(f"animation exceeds 256 MiB: {path.name}")
    if count != len(delays):
        raise ValueError(f"GIF frame count mismatch: {path.name}")
    return first, stream
