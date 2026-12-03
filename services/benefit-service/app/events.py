"""Обмен событиями через RabbitMQ.

Все сервисы публикуют события в один обменник (topic), ключ маршрутизации = название события.
У каждого сервиса своя очередь, привязанная к тем событиям, которые он слушает.
Если переменная RABBITMQ_URL не задана, события не отправляются и не принимаются
(так сервисы можно запускать и тестировать без брокера).
"""
import json
import logging
import os
import threading
from datetime import datetime, timezone
from typing import Callable

import pika

log = logging.getLogger("events")
EXCHANGE = "social-cards"

Handler = Callable[[dict], None]


def enabled() -> bool:
    return bool(os.getenv("RABBITMQ_URL"))


def publish(event: str, data: dict) -> bool:
    """Отправляет событие в брокер. Возвращает True, если оно ушло."""
    url = os.getenv("RABBITMQ_URL")
    if not url:
        log.info("RABBITMQ_URL не задан, событие %s не отправлено", event)
        return False
    body = json.dumps({"event": event, "occurred_at": datetime.now(timezone.utc).isoformat(),
                       "data": data}, default=str)
    try:
        connection = pika.BlockingConnection(pika.URLParameters(url))
        try:
            channel = connection.channel()
            channel.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
            channel.basic_publish(exchange=EXCHANGE, routing_key=event, body=body,
                                  properties=pika.BasicProperties(content_type="application/json",
                                                                  delivery_mode=2))
        finally:
            connection.close()
        log.info("Событие %s отправлено: %s", event, data)
        return True
    except Exception:
        log.exception("Не удалось отправить событие %s", event)
        return False


class Consumer(threading.Thread):
    """Слушает очередь в отдельном потоке и вызывает обработчик для каждого события."""

    def __init__(self, queue: str, handlers: dict[str, Handler]):
        super().__init__(daemon=True, name=f"consumer-{queue}")
        self.queue = queue
        self.handlers = handlers
        self._halt = threading.Event()

    def stop(self) -> None:
        self._halt.set()
        self.join(timeout=5)

    def run(self) -> None:
        url = os.getenv("RABBITMQ_URL")
        while not self._halt.is_set():
            try:
                connection = pika.BlockingConnection(pika.URLParameters(url))
                channel = connection.channel()
                channel.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
                channel.queue_declare(queue=self.queue, durable=True)
                for event in self.handlers:
                    channel.queue_bind(queue=self.queue, exchange=EXCHANGE, routing_key=event)
                channel.basic_qos(prefetch_count=1)
                log.info("Слушаю очередь %s: %s", self.queue, ", ".join(self.handlers))
                for method, _props, body in channel.consume(self.queue, inactivity_timeout=1):
                    if self._halt.is_set():
                        break
                    if method is None:
                        continue
                    try:
                        message = json.loads(body)
                        log.info("Получено событие %s: %s", method.routing_key, message["data"])
                        self.handlers[method.routing_key](message["data"])
                        channel.basic_ack(method.delivery_tag)
                    except Exception:
                        log.exception("Ошибка обработки события %s", method.routing_key)
                        channel.basic_nack(method.delivery_tag, requeue=False)
                channel.cancel()
                connection.close()
            except Exception as exc:
                log.warning("RabbitMQ недоступен (%s), повтор через 5 секунд", exc)
                self._halt.wait(5)


def start_consumer(queue: str, handlers: dict[str, Handler]) -> Consumer | None:
    if not enabled():
        return None
    consumer = Consumer(queue, handlers)
    consumer.start()
    return consumer
