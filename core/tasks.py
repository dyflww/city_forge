"""Small generator task runner for long CityForge operations.

Operators use *execute* for synchronous script calls and *invoke* to start a
generator through this timer.  The generator yields ``(progress, label)`` so
the panel can stay responsive and offer a cancel button.
"""

import time
import traceback

import bpy


_task = None
_INTERVAL = 0.01


def active_info():
    if _task is None:
        return None
    return {
        'name': _task['name'],
        'label': _task['label'],
        'progress': float(_task['progress']),
    }


def active():
    return _task is not None


def cancel_active():
    if _task is None:
        return False
    _task['cancel'] = True
    _task['label'] = f"正在取消：{_task['name']}…"
    return True


def _clear_status():
    try:
        workspace = bpy.context.workspace
        if workspace is not None:
            workspace.status_text_set(None)
    except Exception:
        pass
    try:
        bpy.context.window_manager.progress_end()
    except Exception:
        pass


def _finish(task, cancelled=False, error=None):
    global _task
    _clear_status()
    _task = None
    if error is not None:
        print(f"[CityForge] 任务失败：{task['name']}：{error}")
        callback = task.get('on_error')
        if callback is not None:
            try:
                callback(error)
            except Exception:
                traceback.print_exc()
        return
    if cancelled:
        callback = task.get('on_cancel')
        if callback is not None:
            try:
                callback()
            except Exception:
                traceback.print_exc()
        return
    callback = task.get('on_done')
    if callback is not None:
        try:
            callback(task.get('result'))
        except Exception:
            traceback.print_exc()


def _tick():
    task = _task
    if task is None:
        return None
    if task['cancel']:
        try:
            task['gen'].close()
        except Exception:
            traceback.print_exc()
        _finish(task, cancelled=True)
        return None
    try:
        value = next(task['gen'])
    except StopIteration as stop:
        task['result'] = stop.value
        _finish(task)
        return None
    except Exception as exc:
        traceback.print_exc()
        try:
            task['gen'].close()
        except Exception:
            pass
        _finish(task, error=exc)
        return None
    if isinstance(value, tuple) and len(value) >= 2:
        try:
            task['progress'] = max(0.0, min(1.0, float(value[0])))
        except (TypeError, ValueError):
            pass
        task['label'] = str(value[1] or task['label'])
    elif isinstance(value, (int, float)):
        task['progress'] = max(0.0, min(1.0, float(value)))
    try:
        bpy.context.window_manager.progress_update(int(task['progress'] * 100))
    except Exception:
        pass
    try:
        workspace = bpy.context.workspace
        if workspace is not None:
            workspace.status_text_set(task['label'])
    except Exception:
        pass
    return _INTERVAL


def start(name, generator, on_done=None, on_error=None, on_cancel=None):
    """Start a generator task; raises if another task is still running."""
    global _task
    if _task is not None:
        raise RuntimeError(f"已有任务正在运行：{_task['name']}。请等待或先取消。")
    _task = {
        'name': name,
        'gen': generator,
        'progress': 0.0,
        'label': f"正在{name}…",
        'cancel': False,
        'started': time.time(),
        'result': None,
        'on_done': on_done,
        'on_error': on_error,
        'on_cancel': on_cancel,
    }
    try:
        bpy.context.window_manager.progress_begin(0, 100)
        bpy.context.window_manager.progress_update(0)
    except Exception:
        pass
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.01, persistent=True)
    return True
