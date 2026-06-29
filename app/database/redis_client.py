import os
from typing import Optional

from redis.asyncio import Redis

# Load environment variables from .env file if it exists
# load_dotenv()


class RedisClient:
    _redis: Optional[Redis] = None

    @classmethod
    async def init(cls, url: str = None):
        if cls._redis is None:
            if url is None:
                url = os.environ.get("REDIS_URL")
                if not url:
                    raise RuntimeError("REDIS_URL environment variable not set")
            cls._redis = Redis.from_url(url, decode_responses=True)
        return cls._redis

    @classmethod
    async def get(cls) -> Redis:
        if cls._redis is None:
            await cls.init()
        return cls._redis

    @classmethod
    async def close(cls):
        if cls._redis:
            await cls._redis.close()
            cls._redis = None


redis_client = RedisClient()
