import sys
import asyncio
import httpx
import time

async def buy(client: httpx.AsyncClient, shop_url: str, endpoint: str, user_id: str, idx: int):
    t0 = time.perf_counter()
    try:
        r = await client.post(
            f"{shop_url}{endpoint}",
            json={"user": user_id, "product": "p1", "qty": 1},
            timeout=15.0,
        )
        dt_ms = (time.perf_counter() - t0) * 1000
        return r.status_code, r.text, dt_ms, user_id, idx
    except Exception as e:
        dt_ms = (time.perf_counter() - t0) * 1000
        return 500, str(e), dt_ms, user_id, idx

async def main():
    args = sys.argv[1:]
    without_2pc = "--without-2pc" in args
    positional = [a for a in args if not a.startswith("--")]

    shop_url = positional[0] if len(positional) > 0 else "http://localhost:8080"
    endpoint = "/orders_without_2PC" if without_2pc else "/orders"
    mode_label = "БЕЗ 2PC (послідовний резерв/списання з компенсацією)" if without_2pc else "З 2PC"

    print(f"=== Запуск навантажувального тесту [{mode_label}]: 20 одночасних покупців u1-u20 ===")
    print(f"Цільовий сервіс: {shop_url}{endpoint}")

    batch_start = time.perf_counter()
    async with httpx.AsyncClient() as client:
        tasks = [buy(client, shop_url, endpoint, f"u{i}", i) for i in range(1, 21)]
        results = await asyncio.gather(*tasks)
    total_time = time.perf_counter() - batch_start

    print("\nЧас кожного запиту:")
    for code, _, dt_ms, user_id, idx in results:
        print(f"  #{idx:02d} ({user_id}): HTTP {code} — {dt_ms:.1f} мс")

    latencies = [dt_ms for _, _, dt_ms, _, _ in results]
    status_codes = [code for code, _, _, _, _ in results]
    c_201 = status_codes.count(201)
    c_409 = status_codes.count(409)
    c_402 = status_codes.count(402)
    c_other = [code for code in status_codes if code not in (201, 409, 402)]

    print(f"\nЗагальний час серії: {total_time:.2f} с")
    print(f"Затримка 1 запиту: min={min(latencies):.1f} мс | avg={sum(latencies)/len(latencies):.1f} мс | max={max(latencies):.1f} мс")
    print(f"Відповідей 201 (CONFIRMED): {c_201}")
    print(f"Відповідей 409 (OUT_OF_STOCK): {c_409}")
    print(f"Відповідей 402 (INSUFFICIENT_FUNDS): {c_402}")
    if c_other:
        print(f"Інші коди відповідей: {c_other}")


if __name__ == "__main__":
    asyncio.run(main())