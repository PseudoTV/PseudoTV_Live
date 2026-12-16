#   Copyright (C) 2026 Lunatixz
#
#
# This file is part of PseudoTV Live.
#
# PseudoTV Live is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# PseudoTV Live is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with PseudoTV Live.  If not, see <http://www.gnu.org/licenses/>.
#
# -*- coding: utf-8 -*-
from variables import *
from typing    import Any, Optional, Callable
from concurrent.futures import CancelledError
import gc

class Task(object):
    def __init__(self, func: Callable, args: tuple = (), kwargs: Optional[dict] = None, priority: int = 3, execute_at: float = 0):
        self.func         = func
        self.args         = args
        self.kwargs       = kwargs if kwargs is not None else {}
        self.priority     = priority
        self.execute_at   = execute_at
        self.is_cancelled = False
        self.created_at   = time.time()
        self.task_key     = None

    def cancel(self):
        self.is_cancelled = True

    def __lt__(self, other: "Task") -> bool:
        return self.priority < other.priority

class CustomQueue(object):
    AGE_BOOST_INTERVAL = 20  # seconds between priority aging ticks
    AGE_BOOST_STEP     = 1.0 # priority levels boosted per interval
    MAX_HEAP_SIZE      = 500 # hard limit to prevent memory growth
    LOG_THROTTLE       = 5.0 # seconds between repeated log messages per task
    PLAYBACK_TASK_GAP  = 0.5 # seconds to yield between tasks while a video is playing

    def __init__(self, service: Any, workers: int = THREAD_WORKERS):
        self.service  = service
        self.monitor  = service.monitor
        self.cache    = service.cache
        self.pool     = service.pool
        self.lock     = RLock()
        self.wake     = Event()
        
        self.heap     = []
        self.critical_queue = deque()
        self.pending  = {}
        self.running  = {}
        self.counter  = 0
        self._dedup_registry = {}  # {dedup_key: task_key} — generic dedup for any queued function
        
        self.useExecutor = Globals.settings.getSettingBool('Enable_Executor')
        self.queueThread = Thread(target=self.execute, name=f"{ADDON_ID}.priorityQUE")
        self.queueThread.daemon = True
        
    def log(self, msg: str, level: int = xbmc.LOGDEBUG, throttle: float = 0):
        LOG(f'{self.__class__.__name__}: {msg}', level, throttle=throttle)
        
    def _freeze(self, obj: Any) -> Any:
        if isinstance(obj, list): return tuple(self._freeze(item) for item in obj)
        if isinstance(obj, dict): return tuple(sorted((k, self._freeze(v)) for k, v in obj.items()))
        if isinstance(obj, set):  return frozenset(self._freeze(item) for item in obj)
        return obj
        
    def _get_task_key(self, func: Callable, args: tuple, kwargs: dict) -> tuple:
        return (func.__name__, tuple(self._freeze(arg) for arg in args), tuple(sorted((k, self._freeze(v)) for k, v in kwargs.items())) if kwargs else ())

    def _fmt_args(self, args: tuple, kwargs: dict, maxlen: int = 60) -> str:
        parts = []
        for a in args[:3]:
            s = repr(a)
            parts.append(s if len(s) < 20 else s[:17] + '...')
        for k, v in list(kwargs.items())[:3]:
            s = f'{k}={repr(v)}'
            parts.append(s if len(s) < 25 else s[:22] + '...')
        sig = ', '.join(parts)
        if len(sig) > maxlen: sig = sig[:maxlen-3] + '...'
        return f'({sig})' if sig else '()'

    def _compute_score(self, task: Task) -> float:
        wait_time    = max(0.0, time.time() - task.created_at)
        aging_boost  = (wait_time / self.AGE_BOOST_INTERVAL) * self.AGE_BOOST_STEP
        eff_priority = max(1.0, task.priority - aging_boost)
        return task.execute_at + (eff_priority * 2.0)

    def _evict_lowest(self):
        """Remove the lowest-priority task from the queue when heap is full."""
        if not self.heap: return
        worst_idx = max(range(len(self.heap)), key=lambda i: self.heap[i][0])
        _, _, task = self.heap[worst_idx]
        self.log(f"_evict_lowest, Dropping {task.func.__name__} (Priority: {task.priority}).", xbmc.LOGWARNING)
        task.cancel()
        task_key = self._get_task_key(task.func, task.args, task.kwargs)
        self.pending.pop(task_key, None)
        # Clear dedup keys for evicted task — only if this task still owns them
        for dk in getattr(task, 'dedup_keys', set()):
            if self._dedup_registry.get(dk) == task_key: self._dedup_registry.pop(dk, None)
        self.heap[worst_idx] = self.heap[-1]
        self.heap.pop()
        if self.heap: heapq.heapify(self.heap)

    def pushCritical(self, package: tuple, dedup_keys: Optional[set] = None):
        """Push an urgent task to the critical FIFO queue (bypasses heap & playback gap)."""
        func, args, kwargs = package
        if kwargs is None: kwargs = {}
        task_key = self._get_task_key(func, args, kwargs)
        if not task_key: return
        with self.lock:
            if task_key in self.running or task_key in self.pending:
                return
            task = Task(func, args, kwargs, priority=0, execute_at=time.time())
            task.task_key = task_key
            task.dedup_keys = dedup_keys or set()
            self.pending[task_key] = task
            for dk in task.dedup_keys:
                self._dedup_registry.setdefault(dk, task_key)
            self.critical_queue.append(task)
            self.log(f"pushCritical, {func.__name__}{self._fmt_args(args, kwargs)}", xbmc.LOGDEBUG)
        if not self.monitor.abortRequested() and not self.queueThread.is_alive():
            self.useExecutor = Globals.settings.getSettingBool('Enable_Executor')
            self.queueThread = Thread(target=self.execute, name=f"{ADDON_ID}.queueThread")
            self.queueThread.daemon = True
            self.queueThread.start()

    def push(self, package: tuple, priority: int = 3, delay: int = 0, timer: int = 0, dedup_keys: Optional[set] = None):
        """Push a task to the priority queue.
        
        Args:
            package: Tuple of (func, args, kwargs).
            priority: 1=highest, 5=lowest.
            delay: Seconds to delay execution.
            timer: Absolute timestamp for execution.
            dedup_keys: Set of string keys for cross-task deduplication.
                Tasks sharing the same dedup_key are tracked together —
                callers can check get_queued_dedup_keys() to see which
                keys are already queued before pushing new tasks.
        """
        now = time.time()
        if   timer: execute_at = timer
        elif delay: execute_at = now + delay
        else:       execute_at = now
            
        func, args, kwargs = package
        if kwargs is None: kwargs = {}
        task_key = self._get_task_key(func, args, kwargs)
        if task_key:
            priority = max(1, min(5, int(priority)))
            with self.lock:
                if task_key in self.running and execute_at <= now:
                    self.log(f"push, {func.__name__} skipped (running, dispatched {time.time() - self.running[task_key].created_at:.1f}s ago).", throttle=self.LOG_THROTTLE)
                elif task_key in self.pending:
                    existing_task = self.pending[task_key]
                    if priority < existing_task.priority:
                        self.log(f"push, Upgrading {func.__name__} priority from {existing_task.priority} to {priority}.", xbmc.LOGDEBUG)
                        existing_task.cancel()
                        new_task = Task(func, args, kwargs, priority, execute_at)
                        new_task.task_key = task_key
                        new_task.dedup_keys = getattr(existing_task, 'dedup_keys', set()) | (dedup_keys or set())
                        for dk in new_task.dedup_keys:
                            self._dedup_registry.setdefault(dk, task_key)
                        self.pending[task_key] = new_task
                        self.counter += 1
                        heapq.heappush(self.heap, (self._compute_score(new_task), self.counter, new_task))
                    else:
                        self.log(f"push, {func.__name__} ignored (queued priority {existing_task.priority} <= {priority}).", throttle=self.LOG_THROTTLE)
                else:
                    if len(self.heap) >= self.MAX_HEAP_SIZE: self._evict_lowest()
                    new_task = Task(func, args, kwargs, priority, execute_at)
                    new_task.task_key = task_key
                    new_task.dedup_keys = dedup_keys or set()
                    self.pending[task_key] = new_task
                    # Register dedup keys for this task — enables cross-task deduplication.
                    # setdefault: a later push with the same keys (different task_key,
                    # e.g. chkChannels vs Case 2b direct-push) must not steal ownership
                    # from the task that still holds them.
                    for dk in new_task.dedup_keys:
                        self._dedup_registry.setdefault(dk, task_key)
                    if new_task.dedup_keys:
                        self.log(f"push, {func.__name__} registered {len(new_task.dedup_keys)} dedup keys", xbmc.LOGDEBUG)
                    self.counter += 1
                    heapq.heappush(self.heap, (self._compute_score(new_task), self.counter, new_task))
                    self.log(f"push, {func.__name__}{self._fmt_args(args, kwargs)} (Priority: {priority}).", xbmc.LOGDEBUG)

        if not self.monitor.abortRequested() and not self.queueThread.is_alive():
            self.useExecutor = Globals.settings.getSettingBool('Enable_Executor')
            self.queueThread = Thread(target=self.execute, name=f"{ADDON_ID}.queueThread")
            self.queueThread.daemon = True
            self.queueThread.start()

    def pop(self) -> Optional[Task]:
        with self.lock:
            while not self.monitor.abortRequested() and self.heap:
                _, _, task = heapq.heappop(self.heap)
                task_key = self._get_task_key(task.func, task.args, task.kwargs)
                if task.is_cancelled:
                    if self.pending.get(task_key) is task:
                        self.pending.pop(task_key, None)
                    # Clear dedup keys for cancelled task — only if it still owns them
                    # and no replacement task (e.g. priority upgrade) is pending.
                    if task_key not in self.pending:
                        for dk in getattr(task, 'dedup_keys', set()):
                            if self._dedup_registry.get(dk) == task_key: self._dedup_registry.pop(dk, None)
                    continue
                if self.pending.get(task_key) is task:
                    self.pending.pop(task_key, None)
                task.task_key = task_key
                self.running[task_key] = task
                return task
            return None

    def _finish(self, task: Task):
        """Clean up a completed task — remove from running set and clear dedup keys."""
        if task and task.task_key:
            with self.lock:
                self.running.pop(task.task_key, None)
                # Clear dedup keys for completed task — only if it still owns them
                # (a non-owner finishing early must not free the live owner's keys,
                # or chkChannels re-queues channels mid-build and builds stack).
                dedup_keys = getattr(task, 'dedup_keys', set())
                for dk in dedup_keys:
                    # A pending task with the same task_key is this task's requeued
                    # continuation (busy/guard chains) — it still needs the keys.
                    if self._dedup_registry.get(dk) == task.task_key and task.task_key not in self.pending:
                        self._dedup_registry.pop(dk, None)
                if dedup_keys:
                    self.log(f"_finish, {task.func.__name__} cleared {len(dedup_keys)} dedup keys", xbmc.LOGDEBUG)

    def get_queued_dedup_keys(self, key_prefix: str = '') -> set:
        """Get all dedup keys currently queued (pending or running) matching prefix.
        
        Used by callers to check which items are already queued before pushing
        new tasks. For example, chkChannels checks 'build.' prefix to see which
        channel IDs are already queued for building.
        
        Args:
            key_prefix: Only return keys starting with this prefix.
        
        Returns:
            Set of matching dedup key strings.
        """
        with self.lock:
            return {dk for dk in self._dedup_registry if dk.startswith(key_prefix)}

    def _playerPlaying(self) -> bool:
        """True while any media is playing.

        Uses the addon's Player instance - the codebase's established idiom
        (see manager.py, plugin.py, rules.py, webpoint.py) - falling back to the
        raw condition if the service has no player yet. Deliberately NOT
        service._isPlaying(): that is gated on Run_While_Playing and would go
        False whenever the setting is on (its default), which is exactly when
        the queue is still draining and still janking.
        """
        player = getattr(self.service, 'player', None)
        if player is not None:
            return bool(player.isPlaying())
        return bool(xbmc.getCondVisibility('Player.Playing'))

    def execute(self):
        self.log("execute, Thread execution loop active.", xbmc.LOGINFO)
        while not self.monitor.abortRequested():
            if self.service.pendingShutdown:
                self.log("execute, Shutdown/Abort requested. Exiting queue.", xbmc.LOGINFO)
                break
            elif self.service.suspend():
                self.log("execute, Suspend detected. Idling execution loop...", xbmc.LOGDEBUG)
                while self.service.suspend():
                    if self.service.pendingShutdown: break
                    if self.monitor.abortRequested(): break
                    self.monitor.waitForAbort(1)
                continue
            elif self.service.interrupt():
                self.log("execute, Interrupt active. Idling execution loop...", xbmc.LOGDEBUG)
                while self.service.interrupt():
                    if self.service.pendingShutdown: break
                    if self.monitor.abortRequested(): break
                    self.monitor.waitForAbort(1)
                continue
            elif isMemPressure():
                # RSS above the ceiling (constants RSS_PRESSURE_LIMIT): yield the
                # whole queue until pressure clears — tasks requeue themselves,
                # nothing is lost by idling.
                # idle-until-clear + checkpoint to help the floor decay;
                # per-task priority gates here only if idle-until-clear stalls too long
                self.log("execute, Memory pressure. Idling execution loop...", xbmc.LOGDEBUG)
                try: self.cache.checkpoint()
                except Exception as e: self.log(f"execute, pressure checkpoint failed! {e}", xbmc.LOGDEBUG)
                # reclaim build-churn cycles so the idle floor can actually drop
                try: self.log(f"execute, pressure gc.collect() -> {gc.collect()} unreachable", xbmc.LOGDEBUG)
                except Exception as e: self.log(f"execute, pressure gc failed! {e}", xbmc.LOGDEBUG)
                # after gc: freed pages may need a bionic trim to leave the RSS
                try: self.log(f"execute, pressure trimMalloc -> {trimMalloc()} bytes reclaimed", xbmc.LOGDEBUG)
                except Exception as e: self.log(f"execute, pressure trim failed! {e}", xbmc.LOGDEBUG)
                trimTick = 0
                while isMemPressure():
                    if self.service.pendingShutdown: break
                    if self.monitor.abortRequested(): break
                    trimTick += 1
                    if trimTick % 60 == 0:
                        try: trimMalloc()
                        except Exception: pass
                    self.monitor.waitForAbort(1)
                continue
            else:
                crit_q = getattr(self, 'critical_queue', None)
                with self.lock:
                    if crit_q:
                        crit = crit_q.popleft()
                        self.pending.pop(crit.task_key, None)
                        self.running[crit.task_key] = crit
                    else:
                        crit = None
                if crit is not None:
                    self.log(f"execute, [CRITICAL] {crit.func.__name__}", xbmc.LOGDEBUG)
                    try:
                        crit.func(*crit.args, **crit.kwargs)
                    except Exception as e:
                        self.log(f"execute, critical failed! {e}", xbmc.LOGERROR)
                    finally:
                        self._finish(crit)
                    continue

                now = time.time()
                with self.lock:
                    ready = False
                    if self.heap:
                        _, _, top_task = self.heap[0]
                        if top_task.execute_at and top_task.execute_at > now:
                            wait = min(top_task.execute_at - now, SERVICE_INTERVAL)
                        else:
                            ready = True
                            wait = 0
                    else:
                        wait = SERVICE_INTERVAL
                
                if not ready:
                    if wait > 0: self.monitor.waitForAbort(wait)
                    continue

                # Playback: pace the drain. The loop otherwise fires ready tasks
                # back-to-back (and with the executor on, submits them all in one
                # burst) - that competes with the decoder for CPU and the main
                # thread.
                if self._playerPlaying():
                    if self.monitor.waitForAbort(self.PLAYBACK_TASK_GAP):
                        break
                    continue   # re-evaluate; task stays in the heap, nothing is dropped

                task = self.pop()
                if task is None:
                    self.monitor.waitForAbort(SERVICE_INTERVAL)
                    continue
                
                self.log(f"execute, {task.func.__name__} (Priority: {task.priority}).", xbmc.LOGDEBUG)
                try:
                    if self.useExecutor:
                        try:
                            future = self.pool._executor.submit(task.func, *task.args, **task.kwargs)
                        except (RuntimeError, AttributeError) as pool_err:
                            # Pool shut down (e.g. after a pendingRestart while
                            # Enable_Executor is on) — run synchronously rather than
                            # killing the queue for every remaining task.
                            self.log(f"execute, pool unavailable ({pool_err}), running {task.func.__name__} synchronously", xbmc.LOGWARNING)
                            task.func(*task.args, **task.kwargs)
                            self._finish(task)
                            continue
                        future.add_done_callback(lambda f, t=task: self._finish(t))
                        future.add_done_callback(self._future_callback)
                    else: 
                        task.func(*task.args, **task.kwargs)
                except Exception as e: self.log(f"execute, failed! {e}", xbmc.LOGERROR)
                finally:
                    if not self.useExecutor:
                        self._finish(task)
        self.shutdown()
        self.log("execute, finished: shutting down...")


    def _future_callback(self, future: Any):
        try: 
            future.result(timeout=0)
        except CancelledError:
            pass  # expected during pool shutdown — not an error
        except Exception as e: 
            self.log(f"_future_callback, failed! {e}", xbmc.LOGERROR)


    def shutdown(self, wait: bool = False, cancel: bool = True):
        try: 
            self.pool._executor.shutdown(wait=wait, cancel_futures=cancel)
            self.log("shutdown, pool")
        except Exception as e: self.log("shutdown failed: %s" % e, xbmc.LOGDEBUG)
        try: self.cache.checkpoint()
        except Exception as e: self.log(f"cache checkpoint failed! {e}", xbmc.LOGERROR)
