"""Leads localhost ports of a container to the same port of the door, byte by byte."""
import asyncio


async def pipe(r, w):
    try:
        while b := await r.read(65536):
            w.write(b); await w.drain()
    except OSError:
        pass
    finally:
        w.close()


async def main(ports):
    def handler(port):
        async def one(r, w):
            try:
                r2, w2 = await asyncio.open_connection("sst-door", port)
            except OSError:
                return w.close()
            await asyncio.gather(pipe(r, w2), pipe(r2, w))
        return one
    await asyncio.gather(*[(await asyncio.start_server(handler(p), "127.0.0.1", p)).serve_forever() for p in ports])


def serve(ports):
    asyncio.run(main(ports))
