"""執行期間不讓 Windows 因閒置睡眠。

2026-12-08：電腦被排程叫醒後沒人碰，Windows 用「無人看管睡眠」幾分鐘就睡回去，
分點回測卡了 8 小時、睡醒時網路還沒連上就連續失敗停掉。SetThreadExecutionState 只在
這個程序活著時有效，結束（或例外）就還原；不是 Windows 時什麼都不做。
不擋關螢幕，也不擋使用者手動按睡眠。
"""
import logging
from contextlib import contextmanager

logger = logging.getLogger(__name__)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _default_setter():
    try:
        import ctypes
        return ctypes.windll.kernel32.SetThreadExecutionState
    except (ImportError, AttributeError, OSError):
        return None


def _call(setter, flags: int) -> None:
    try:
        if not setter(flags):
            logger.warning("SetThreadExecutionState(%#x) 回傳失敗", flags)
    except Exception as exc:  # 擋睡眠失敗不能讓正事跑不了
        logger.warning("無法設定防睡眠：%s", exc)


@contextmanager
def keep_awake(setter=None):
    setter = setter or _default_setter()
    if setter is None:
        yield
        return
    _call(setter, ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    try:
        yield
    finally:
        _call(setter, ES_CONTINUOUS)
