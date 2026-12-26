"""Runs in the pod of pod.sh: passes everything from its own port 5432 on to the new database. Only `kubectl port-forward` reaches that port.
It can't read what it passes on: the encryption is between the two ends."""
import asyncio
import os


async def passing(source, target):
    try:
        while data := await source.read(1 << 16):
            target.write(data)
            await target.drain()
    except OSError:
        pass
    finally:
        target.close()


async def visitor(source, target):
    try:
        there = await asyncio.open_connection(os.environ["DATABASE_HOST"], 5432)
    except OSError as error:
        print("the database doesn't answer:", type(error).__name__, flush=True)
        target.close()
        return
    await asyncio.gather(passing(source, there[1]), passing(there[0], target))


async def main():
    async with await asyncio.start_server(visitor, "127.0.0.1", 5432) as door:
        await door.serve_forever()


asyncio.run(main())
