import asyncio
import httpx
import random
import uuid

API_URL = "http://127.0.0.1:8000"
EXP_NAME = "button_color_test"
TOTAL_USERS = 5000  # Объем выборки
CONCURRENCY = 20    # Количество параллельных потоков

# Задаем "реальную" вероятность клика (то, что мы хотим обнаружить)
TRUE_CR_A = 0.05    # 5%
TRUE_CR_B = 0.07    # 7% (вариант B на 40% лучше)

async def simulate_user(client, semaphore):
    async with semaphore:
        user_id = f"sim_{uuid.uuid4().hex[:8]}"
        try:
            # 1. Получаем вариант от сервера
            resp = await client.get(f"{API_URL}/client_config/{EXP_NAME}?user_id={user_id}")
            variant = resp.json()['variant']
            
            # Логируем просмотр
            await client.post(f"{API_URL}/log_event", json={
                "user_id": user_id, "experiment_name": EXP_NAME,
                "variation": variant, "event_type": "view"
            })

            # 2. Имитируем вероятность клика на основе выданного варианта
            threshold = TRUE_CR_A if variant == "A" else TRUE_CR_B
            if random.random() < threshold:
                await client.post(f"{API_URL}/log_event", json={
                    "user_id": user_id, "experiment_name": EXP_NAME,
                    "variation": variant, "event_type": "click"
                })
        except Exception as e:
            pass

async def main():
    semaphore = asyncio.Semaphore(CONCURRENCY)
    async with httpx.AsyncClient(timeout=10) as client:
        tasks = [simulate_user(client, semaphore) for _ in range(TOTAL_USERS)]
        print(f"Запуск симуляции на {TOTAL_USERS} пользователей...")
        await asyncio.gather(*tasks)
        print("Симуляция завершена. Проверьте админку.")

if __name__ == "__main__":
    asyncio.run(main())