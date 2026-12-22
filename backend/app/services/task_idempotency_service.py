import json
from hashlib import sha256
from uuid import uuid4

from celery import Task
from celery.states import PENDING, READY_STATES
from kombu.exceptions import EncodeError
from redis.exceptions import RedisError

from app.core.config import settings
from app.core.redis_client import redis_client, release_lock


class CollectRequestConflict(Exception):
    """The same user's key was already used with different task parameters."""


class CollectDispatchUnconfirmed(Exception):
    """The broker may already have received the message."""

    def __init__(self, task_id: str | None = None):
        self.task_id = task_id


class TaskIdempotencyService:
    def __init__(self, user_id: int, task: Task):
        self.task = task
        self.scope = f"{user_id}:{task.name}"
        self.ttl = settings.task_idempotency_ttl_seconds
        # Keep status authorization through Celery's default result lifetime.
        self.owner_ttl = max(self.ttl, 86400)

    def _owner_key(self, task_id: str) -> str:
        return f"collect:owner:{self.scope}:{task_id}"

    def owns(self, task_id: str) -> bool:
        return redis_client.get(self._owner_key(task_id)) is not None

    def _claim(self, key: str, token: str) -> str | None:
        fingerprint = token.split(":", 1)[0]
        for _ in range(4):
            if redis_client.set(key, token, nx=True, ex=self.ttl):
                return None
            previous = redis_client.get(key)
            if previous is None:
                continue
            previous_fingerprint, task_id = previous.split(":", 1)
            if fingerprint != previous_fingerprint:
                raise CollectRequestConflict
            delivery = redis_client.get(self._owner_key(task_id))
            if delivery is None:
                raise CollectDispatchUnconfirmed
            state = self.task.AsyncResult(task_id).state
            if delivery != "submitted":
                # Celery also uses PENDING for IDs it has never seen. Even a
                # completed result may be the first evidence of a lost ACK.
                if state == PENDING:
                    raise CollectDispatchUnconfirmed(task_id)
                return task_id
            if state not in READY_STATES:
                return task_id
            # Allow intentional reruns after completion without opening a
            # delete/reclaim gap for a different payload or a second rerun.
            if redis_client.eval(
                "if redis.call('get', KEYS[1]) ~= ARGV[1] then return 0 end "
                "redis.call('set', KEYS[1], ARGV[2], 'EX', ARGV[3]) return 1",
                1, key, previous, token, self.ttl,
            ):
                return None
        raise CollectDispatchUnconfirmed

    def submit(self, idempotency_key: str | None, kwargs: dict) -> dict:
        task_id = str(uuid4())
        key = None
        if idempotency_key is not None:
            digest = sha256(idempotency_key.encode()).hexdigest()
            key = f"collect:request:{self.scope}:{digest}"
            fingerprint = sha256(json.dumps(kwargs, sort_keys=True).encode()).hexdigest()
            token = f"{fingerprint}:{task_id}"
            existing = self._claim(key, token)
            if existing:
                return {"task_id": existing, "status": "deduplicated"}

        owner_key = self._owner_key(task_id)
        try:
            redis_client.set(owner_key, "publishing", ex=self.owner_ttl)
        except RedisError:
            if key:
                release_lock(redis_client, key, token)
            raise
        try:
            self.task.apply_async(kwargs=kwargs, task_id=task_id, retry=False)
            redis_client.set(owner_key, "submitted", ex=self.owner_ttl)
        except EncodeError as exc:
            # Serialization failed before the broker could accept this request.
            if key:
                release_lock(redis_client, key, token)
            redis_client.delete(owner_key)
            raise CollectDispatchUnconfirmed from exc
        except Exception as exc:
            # Lost acknowledgement: retain the claim until a result or expiry.
            raise CollectDispatchUnconfirmed(task_id) from exc
        return {"task_id": task_id, "status": "submitted"}
