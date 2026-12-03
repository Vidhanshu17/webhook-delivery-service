import random
from locust import HttpUser, between, task


class WebhookProducerUser(HttpUser):
    wait_time = between(0.05, 0.2)

    @task
    def publish_order_event(self):
        self.client.post(
            "/api/v1/events",
            json={
                "event_type": "order.created",
                "payload": {
                    "order_id": f"ord_{random.randint(100000, 999999)}",
                    "amount": random.randint(100, 50000),
                    "currency": "INR",
                },
            },
        )
