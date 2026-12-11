"""Queue consumer: one message = one bank file to ingest and match."""
import json
import logging
import os
from typing import cast

import pika
from pika.adapters.blocking_connection import BlockingChannel
from pika.spec import Basic
from tenacity import retry, stop_after_attempt, wait_fixed

from .matching import ingest, run_matching

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("worker")


def handle(
    ch: BlockingChannel,
    method: Basic.Deliver,
    _properties: pika.BasicProperties,
    body: bytes,
) -> None:
    try:
        message = cast(dict[str, object], json.loads(body))
        path = message.get("path")
        if not isinstance(path, str):
            raise ValueError("Queue message must contain a file path")
        ingest(path)
        run_matching()
    except Exception:
        log.exception("Reconciliation job failed")
        ch.basic_nack(method.delivery_tag, requeue=False)
    else:
        ch.basic_ack(method.delivery_tag)


@retry(stop=stop_after_attempt(10), wait=wait_fixed(3), reraise=True)
def connect() -> pika.BlockingConnection:
    # Long heartbeat: the LLM step can block this consumer for a while.
    params = pika.URLParameters(os.environ["RABBITMQ_URL"])
    params.heartbeat = 600
    return pika.BlockingConnection(params)


if __name__ == "__main__":
    ch = connect().channel()
    ch.queue_declare("reconcile", durable=True)
    ch.basic_qos(prefetch_count=1)
    ch.basic_consume("reconcile", handle)
    log.info("Waiting for bank files...")
    ch.start_consuming()
