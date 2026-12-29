"""Build desktop icons from MERIT mark geometry using only the standard library."""
from pathlib import Path
import struct
import zlib

WEB = Path(__file__).resolve().parent / "web"
STRIPES = (
    ((1,27),(10,5),(15,5),(7,27)),
    ((10,27),(19,5),(24,5),(15,27)),
    ((19,27),(28,5),(30,5),(36,27),(31,27),(29,18),(25,27)),
)


def row_edges(y):
    edges = []
    for shape in STRIPES:
        for (x1,y1),(x2,y2) in zip(shape, shape[1:]+shape[:1]):
            if min(y1,y2) <= y < max(y1,y2):
                x = x1 + (y-y1)*(x2-x1)/(y2-y1)
                edges.append(6.84 + 1.36*x)
    return sorted(edges)


def chunk(tag, payload):
    return struct.pack(">I",len(payload))+tag+payload+struct.pack(">I",zlib.crc32(tag+payload))


def png(n):
    from bisect import bisect
    samples = 4 if n < 128 else 2
    step = 64 / (n*samples)
    data = bytearray()
    colors = ((115,139,255),(72,86,214),(43,37,123))
    for j in range(n):
        data.append(0)
        ys = [(j*samples+s+0.5)*step for s in range(samples)]
        lines = [(y,row_edges((y-10.24)/1.36)) for y in ys]
        for i in range(n):
            fill = inside = 0
            for s in range(samples):
                x = (i*samples+s+0.5)*step
                for y,edges in lines:
                    if abs((x-32)/32)**3.6 + abs((y-32)/32)**3.6 <= 1:
                        inside += 1
                        fill += bisect(edges,x) % 2
            u = (i+j+1)/n
            k = int(u>=1)
            weight = fill/max(1,inside)
            for a,b in zip(colors[k],colors[k+1]):
                data.append(round(255*weight+(1-weight)*(a+(u-k)*(b-a))))
            data.append(round(255*inside/samples**2))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR",struct.pack(">IIBBBBB",n,n,8,6,0,0,0))
            +chunk(b"IDAT",zlib.compress(data,9))+chunk(b"IEND",b""))


def ico(sizes=(16,24,32,48,64,128,256)):
    header = struct.pack("<HHH",0,1,len(sizes))
    frames = bytearray()
    for n in sizes:
        data = png(n)
        offset = 6+16*len(sizes)+len(frames)
        header += struct.pack("<BBBBHHII",n%256,n%256,0,0,1,32,len(data),offset)
        frames.extend(data)
    return header+frames


def build(root=WEB):
    for name,render in (("icon192.png", lambda: png(192)),("icon512.png",lambda: png(512)),("merit.ico",ico)):
        target = root/name
        if not target.exists():
            body = render()
            with target.open("xb") as stream:
                stream.write(body)


if __name__ == "__main__":
    build()
