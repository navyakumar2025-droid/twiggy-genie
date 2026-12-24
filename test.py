import subprocess, time, asyncio, json, urllib.request
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
p = subprocess.Popen(["python", "app.py"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(3)
async def main():
    t = json.load(urllib.request.urlopen("http://localhost:8000/api/eval/token",
        b'{"diet":"veg","allergens":["peanut"],"city":"Mumbai"}'))["token"]
    async with streamablehttp_client("http://localhost:8000/mcp", headers={"Authorization": f"Bearer {t}"}) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            res = (await s.call_tool("search_restaurants", {"max_price": 300})).structuredContent["result"]
            await s.call_tool("add_to_cart", {"dish_id": res[0]["dishes"][0]["id"]})
            bad = await s.call_tool("place_order", {"confirmation_id": "x"}); assert bad.isError
            c = (await s.call_tool("preview_order", {})).structuredContent
            o = await s.call_tool("place_order", {"confirmation_id": c["confirmation_id"]})
            assert not o.isError, o.content
            print("PASS", o.structuredContent)
try: asyncio.run(main())
finally: p.kill()
