from functools import lru_cache

from app.profiling.profiler import Profiler


@lru_cache
def get_profiler() -> Profiler:
    return Profiler({"/chat", "/chat/quick"})
