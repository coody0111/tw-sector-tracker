"""
排程總控制器。負責：判斷交易日/盤中時間窗、取得執行鎖、呼叫 main.py、
讀取執行摘要、決定要不要通知、寫 scheduler.log。
見 docs/scheduler.md 完整規格。

Usage:
    python scripts/run_scheduled.py intraday
    python scripts/run_scheduled.py close
    python scripts/run_scheduled.py preopen      # 每天 20:00＋平日 08:00：資料到齊才發布個股推薦（main.py --publish-recommend）
    python scripts/run_scheduled.py morning      # 交易日 08:00：開盤前訊息（夜盤＋美股＋台積電 ADR），不跑 main.py
    python scripts/run_scheduled.py test-notify
"""
import hashlib
import json
import logging
import os
import subprocess
import sys
import time
from datetime import date, datetime, time as dt_time
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
# 直接執行 `python scripts/run_scheduled.py`（而非用 pytest）時，Python 只會把
# scripts/ 加進 sys.path，專案根目錄不會自動在路徑上，底下 `from notifications.telegram
# import ...` 會找不到 notifications 套件（ModuleNotFoundError）。比照
# scripts/build_universe.py、scripts/update_exchange.py 既有慣例，在任何專案內 import
# 之前手動把根目錄插進 sys.path。
sys.path.insert(0, str(_PROJECT_ROOT))

_LOCK_PATH = _PROJECT_ROOT / "logs" / "scheduler.lock"
_SUMMARY_PATH = _PROJECT_ROOT / "logs" / "latest_summary.json"
_LOG_PATH = _PROJECT_ROOT / "logs" / "scheduler.log"

# logs/ 被 gitignore，全新 clone 下不存在——logging.basicConfig 用 filename= 直接開檔會
# FileNotFoundError，必須先確保目錄存在。
_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    filename=str(_LOG_PATH), level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)

# 模組層級 import：sys.path 已在上面修好，不需要延到 main() 內才 import。
from notifications.telegram import send_telegram_message, TelegramConfigError  # noqa: E402
from subproc import run_tree  # noqa: E402
from recommend.weekly_chips import mark_notified, notified_date  # noqa: E402
from recommend.telegram_format import (  # noqa: E402
    compose_preopen_message, compose_recommend_message, compose_report_message, compose_weekly_message,
)

_MARKET_OPEN = dt_time(9, 0)
_MARKET_CLOSE = dt_time(13, 30)  # TWSE 正式收盤時間，僅供參考語意，不直接拿來判斷排程窗口
# 2026-09-07 需求：13:30 收盤後原本完全沒有監控動作，改成盤中排程一路輪詢到 15:00
# （intraday模式本身冪等，should_notify_intraday()看資料異常沒變就不會重複通知，多跑幾次無副作用）。
# 收盤摘要 2026-12-06 起改 17:00（等三大法人公布），15:00～17:00 沒有排程在跑。
_INTRADAY_POLL_END = dt_time(15, 0)


def is_trading_day(d: date) -> bool:
    """交易日判斷改用 config.is_trading_day（官方行事曆＋假日清單）。
    原本只排除週末，國定假日照跑盤中流程，把前一交易日的報價寫成休市日的行情複本
    （2026-10-22 bug-reports：07-10、09-25、09-28、10-09、10-23）。"""
    from config import is_trading_day as _is_trading_day
    return _is_trading_day(d.isoformat())


def is_market_hours(now: datetime) -> bool:
    """週一至週五 09:00-15:00（含端點）——盤中排程的執行窗口，比TWSE正式收盤(13:30)
    晚，多覆蓋13:30~15:00這段緩衝，讓收盤摘要前也有監控動作，不是「真的還在交易」的意思。"""
    if not is_trading_day(now.date()):
        return False
    return _MARKET_OPEN <= now.time() <= _INTRADAY_POLL_END


def _win_pid_alive(pid: int) -> bool:
    """Windows 不能用 `os.kill(pid, 0)` 探活：signal 0 在 Windows 等於 TerminateProcess，活的會被砍掉；
    PID 不存在時 Python 3.11 丟的是 SystemError（不是 OSError）、沒被接住，整支排程直接閃退、
    log 一行都沒有（2026-11-03 22:00 留下過期鎖後，11/04 盤中、收盤全部沒跑）。改用 OpenProcess 查。"""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    PROCESS_QUERY_LIMITED_INFORMATION, ERROR_ACCESS_DENIED, STILL_ACTIVE = 0x1000, 5, 259

    if pid <= 0 or pid > 0xFFFFFFFF:
        return False
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ctypes.get_last_error() == ERROR_ACCESS_DENIED  # 存在但沒權限查＝還活著
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True  # 查不到結束碼就保守當作還活著，不搶鎖
        return code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


class ExecutionLock:
    """檔案鎖：`logs/scheduler.lock` 存持鎖程序的 PID。程序異常結束後鎖必須能自動釋放——
    檢查該 PID 是否還活著（POSIX 用 `os.kill(pid, 0)`，Windows 用 `_win_pid_alive`），不活著就視為
    過期鎖，直接接管（見 docs/scheduler.md §8.1）。活著但鎖太舊＝卡住，見 `_notify_if_lock_stuck`。"""

    def __init__(self, lock_path: str = None):
        self.lock_path = Path(lock_path) if lock_path else _LOCK_PATH
        self.held_pid = None  # acquire() 失敗時記下持鎖的 PID

    def age_seconds(self) -> float | None:
        """鎖檔存在多久了（看檔案修改時間）；沒有鎖檔回 None。"""
        try:
            return time.time() - self.lock_path.stat().st_mtime
        except OSError:
            return None

    def _pid_alive(self, pid: int) -> bool:
        if os.name == "nt":
            return _win_pid_alive(pid)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True  # process exists, we just can't signal it — still alive
        except OSError:
            return False
        except ValueError:
            return False
        return True

    def acquire(self, quiet: bool = False) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        if self.lock_path.exists():
            try:
                held_pid = int(self.lock_path.read_text(encoding="utf-8").strip())
            except (ValueError, OSError):
                held_pid = None
            if held_pid and self._pid_alive(held_pid):
                self.held_pid = held_pid
                if not quiet:
                    logger.warning("執行鎖被 PID %d 持有，本次直接結束", held_pid)
                return False
            logger.info("偵測到過期鎖（PID %s 已不存在），自動接管", held_pid)
        self.lock_path.write_text(str(os.getpid()), encoding="utf-8")
        return True

    def release(self) -> None:
        try:
            self.lock_path.unlink()
        except FileNotFoundError:
            pass


# 收盤／推薦發布拿不到鎖時等多久（2026-12-01 Debugger：盤中最後一輪 14:59 才開始，15:00 收盤拿不到鎖就結束，
# 11/30、12/01 兩天收盤都沒跑）。盤中一輪最多 540 秒就會被砍，等 600 秒一定等得到；盤中自己不等，跳過就好。
_LOCK_WAIT_SEC = {"close": 600, "preopen": 600}
_LOCK_POLL_SEC = 15


def acquire_with_wait(lock: "ExecutionLock", wait_sec: float, poll_sec: float = _LOCK_POLL_SEC,
                      sleep=time.sleep, clock=time.monotonic) -> bool:
    """拿鎖；拿不到就每 poll_sec 秒再試，最多等 wait_sec 秒。"""
    deadline = clock() + wait_sec
    if lock.acquire(quiet=wait_sec > 0):
        return True
    while clock() < deadline:
        logger.info("執行鎖被 PID %s 持有，等它結束（最多再等 %.0f 秒）", lock.held_pid, deadline - clock())
        sleep(poll_sec)
        if lock.acquire(quiet=True):
            return True
    if wait_sec > 0:                  # 不等的（盤中）acquire() 自己已經印過「本次直接結束」
        logger.warning("等了 %.0f 秒執行鎖仍被 PID %s 持有，本次放棄", wait_sec, lock.held_pid)
    return False


_INTRADAY_TIMEOUT_SEC = 540   # 每 10 分鐘一輪（一輪約 2.5 分）；超過 9 分鐘就砍，別擋到下一輪
_CLOSE_TIMEOUT_SEC = 5400
_PREOPEN_TIMEOUT_SEC = 3000   # 新一週集保約 20～35 分鐘＋推薦重跑；平日 08:00 那次要在 09:00 前結束
_TIMEOUTS = {"intraday": _INTRADAY_TIMEOUT_SEC, "close": _CLOSE_TIMEOUT_SEC, "preopen": _PREOPEN_TIMEOUT_SEC}


def run_main_py(mode: str, summary_path: str, timeout: int = _INTRADAY_TIMEOUT_SEC) -> dict:
    """呼叫 `python main.py`。intraday 模式帶 --realtime，close 模式帶 --require-today。
    兩種模式都帶 --summary-json。回傳 {returncode, stdout, stderr}。"""
    cmd = [sys.executable, str(_PROJECT_ROOT / "main.py")]
    if mode == "intraday":
        cmd += ["--realtime"]  # 2026-11-04 Cody：盤中每輪都推上網站（原本 --no-push，網站整個盤中都是舊的）
    elif mode == "preopen":
        cmd += ["--publish-recommend"]
    elif mode == "close":
        cmd += ["--require-today"]  # main() 已確認今天是交易日：行情還是前一天的＝來源沒更新，要重試
    cmd += ["--summary-json", summary_path]

    # run_tree：逾時時連 main.py 底下的 git 等孫程序一起結束，不然它們拿著 pipe，這裡會一直卡住、鎖不放
    result = run_tree(
        cmd, timeout=timeout, cwd=str(_PROJECT_ROOT),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    return {"returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr}


EXIT_PRICES_NOT_READY = 75    # 同 main.EXIT_PRICES_NOT_READY（不 import main：太重，測試會核對兩邊一致）
_CLOSE_ATTEMPTS = 3           # 收盤行情沒到齊：一天只排一輪，自己重試（2026-12-28）
_CLOSE_RETRY_WAIT_SEC = 600


def run_with_retry(mode: str, summary_path: str, timeout: int, sleep=time.sleep) -> dict:
    """跑 main.py；收盤那輪行情還沒到齊就等一下重試，其他失敗不重試。"""
    attempts = _CLOSE_ATTEMPTS if mode == "close" else 1
    for attempt in range(1, attempts + 1):
        result = run_main_py(mode, summary_path, timeout=timeout)
        if result["returncode"] != EXIT_PRICES_NOT_READY or attempt == attempts:
            return result
        logger.warning("收盤行情還沒到齊（第 %d/%d 次），%d 分鐘後重試", attempt, attempts, _CLOSE_RETRY_WAIT_SEC // 60)
        sleep(_CLOSE_RETRY_WAIT_SEC)


_STATE_PATH = _PROJECT_ROOT / "data" / "notification_state.json"


def load_summary(path: str) -> dict | None:
    p = Path(path)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        logger.error("讀取 summary JSON 失敗：%s", path)
        return None


def compute_signal_hash(summary: dict) -> str:
    """只 hash 會影響盤中通知內容的欄位（資料異常清單），
    避免 duration_seconds/started_at 這類每次都不同的欄位讓 hash 永遠不一樣。"""
    payload = json.dumps(sorted(summary.get("warnings") or []), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load_notification_state(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        logger.warning("notification_state.json 損毀，視為空狀態重建：%s", path)
        return {}


def save_notification_state(path: str, state: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def should_notify_intraday(summary: dict, prev_state: dict) -> bool:
    """盤中只在有資料異常、而且跟上次通知的不一樣時發（2026-12-06 Cody：融資背離警示回測只有 54%，拿掉）。"""
    return bool(summary.get("warnings")) and compute_signal_hash(summary) != prev_state.get("last_signal_hash")


def _fmt_lots(n: int) -> str:
    return f"{n:,}張"


def compose_intraday_message(summary: dict) -> str:
    """盤中通知：只講資料異常（見 docs/scheduler.md §7.1/§7.4），不帶任何行情或觀察用內容。"""
    now_str = datetime.now().strftime("%H:%M")
    warnings = summary.get("warnings") or []
    return "\n".join([f"台股盤中資料異常｜{now_str}", "", *warnings])


def settlement_line(kind: str, day: date, path: Path | None = None) -> str | None:
    """結算提醒（2026-12-16 Cody，規格 docs/design/specs/2026-12-16-settlement-calendar.md）。
    kind="today"：晨報（今天結算）；kind="tomorrow"：收盤摘要（下個交易日結算）。讀不到行事曆就不加、記 log。"""
    from export.settlement_data import load
    from processors.settlement_calendar import today_line, tomorrow_line
    cal = load(path or _PROJECT_ROOT / "data" / "settlement_calendar.json")
    if cal is None:
        logger.warning("結算日行事曆讀不到（data/settlement_calendar.json），這則不加結算提醒")
        return None
    return (today_line if kind == "today" else tomorrow_line)(cal, day)


def with_line_after_title(msg: str, line: str | None) -> str:
    """把一行插在訊息第一行（標題）後面，前後空一行；line 是 None 就原樣回傳。"""
    if not line:
        return msg
    nl = chr(10)
    title, _, rest = msg.partition(nl)
    body = title + nl + nl + line
    return body + nl + rest if rest else body


def compose_close_message(summary: dict, site_url: str) -> str:
    """收盤摘要（17:00）：今日籌碼動向（三大法人買超前 10，純觀察，非推薦）。
    籌碼動向區塊必須帶誠實揭露文字，避免被誤讀成推薦訊號（見 docs/scheduler.md §7.6）。
    2026-12-06 Cody：融資警示拿掉（回測只有 54%）；15:00 法人還沒公布、這段一直是空的，改 17:00 發，
    哪個市場的法人還沒到就寫出來，不發看不出原因的空訊息。"""
    lines = [
        f"台股收盤摘要｜{summary.get('trade_date', '')}", "",
        f"市場狀態：{summary.get('market_regime_label', '未知')}",
    ]

    flow = summary.get("flow_watch", [])
    if flow:
        lines.append("")
        lines.append("── 今日籌碼動向（純觀察，非推薦）──")
        for f in flow[:10]:
            ratio = f.get("vs_avg20_ratio")
            turnover = f.get("turnover")
            ratio_str = f"近20日法人平均買賣超的{ratio}倍" if ratio is not None else "近20日法人資料不足"
            turnover_str = f"成交值{turnover / 1e8:.1f}億" if turnover else "成交值資料不足"
            lines.append("")
            lines.append(f"{f.get('stock_id', '?')} {f.get('stock_name', '?')}")
            lines.append(f"買超 {_fmt_lots(f.get('net_buy_lots', 0))}｜{ratio_str}｜{turnover_str}")
        lines.append("")
        lines.append("（僅陳述今日買超事實，不代表預測後續漲跌）")
    missing = summary.get("flow_watch_missing") or []
    if missing:
        lines.append("")
        lines.append(f"三大法人：{'、'.join(missing)}資料未到，晚上報告會補")

    lines.append("")
    lines.append(f"資料完整性：{'正常' if not summary.get('warnings') else '、'.join(summary['warnings'])}")
    if summary.get("git_pushed"):
        lines.append(f"網站已更新：{site_url}")
    else:
        lines.append("網站未推送")
    for alert in summary.get("exit_alerts", []):
        lines.extend(["", alert["text"]])
    return "\n".join(lines)


def send_close_message(summary, site_url, close_day):
    msg = with_line_after_title(compose_close_message(summary, site_url), settlement_line("tomorrow", close_day))
    if send_telegram_message(msg) and summary.get("exit_alerts"):
        from notifications.exit_alerts import mark_sent
        try:
            mark_sent(summary["exit_alerts"])
        except OSError:
            logger.exception("分點提醒已發送，但無法記錄波段")


def send_recommend_message(summary: dict, site_url: str) -> None:
    """個股推薦表格（規格 E21）＋近 21 天最強族群前 5；新訊號和族群排行都沒有才不發（2026-10-27：沒有新訊號也要看族群摘要）。
    每日報告帶了本週籌碼重點、而且送出成功，就記成週報已通知（2026-12-06 Cody：週六兩則合併成一則）。"""
    rec = summary.get("recommend")
    report = (rec or {}).get("report")
    if not rec or not (report or rec.get("new") or (rec.get("leaders") or {}).get("sectors")):
        return
    url = site_url.rstrip("/") + "/recommend.html"
    try:
        msg = (compose_report_message(report, _report_url(site_url, report["date"]), rec) if report
               else compose_recommend_message(rec, rec.get("taiex_above_ma20"), url))
        sent = send_telegram_message(msg, parse_mode="HTML")
    except TelegramConfigError:
        raise
    except Exception as exc:
        # 推薦訊息組裝失敗不能讓整個收盤通知變成「執行失敗」，記下來就好
        logger.error("個股推薦訊息組裝或發送失敗：%s", exc)
        return
    weekly = (report or {}).get("weekly")
    if sent and weekly:
        mark_notified(weekly["date"])
        logger.info("本週籌碼 %s 跟每日報告一起通知", weekly["date"])


def _report_url(site_url: str, day: str) -> str:
    """固定連到那一天的報告：週五報告週六晚上才發，report.html 下一個交易日就換掉了。"""
    return f"{site_url.rstrip('/')}/reports/{day}.html"


def send_preopen_message(summary: dict, site_url: str) -> None:
    """推薦發布（main.publish_recommend）：第一次發布訊號日 → 完整推薦表格（沒有新訊號就不發）；
    同一訊號日資料更新重跑 → 只發多出來的新訊號與撤回（附理由）；還在等資料 → 不發。"""
    rec = summary.get("recommend")
    if not rec:
        logger.info("推薦發布：沒有發布（等待資料：%s）", "、".join(summary.get("waiting") or []) or "無／已發布過")
        if summary.get("price_blocked"):
            send_telegram_message("個股推薦沒有發布：一直抓不到官方收盤價。\n請看 logs/run.log，或手動重跑收盤。")
        return
    if summary.get("first"):
        send_recommend_message(summary, site_url)
        if summary.get("withdrawn"):                       # 舊版推薦重算後撤回的，也要讓 Cody 知道
            msg = compose_preopen_message(rec, [], summary["withdrawn"], site_url.rstrip("/") + "/recommend.html")
            if msg:
                send_telegram_message(msg, parse_mode="HTML")
        logger.info("推薦發布：%s 第一次發布，新訊號 %d 檔", rec.get("trade_date"), sum(g["count"] for g in rec.get("new") or []))
        return
    msg = compose_preopen_message(rec, summary.get("added") or [], summary.get("withdrawn") or [],
                                  site_url.rstrip("/") + "/recommend.html")
    if msg:
        send_telegram_message(msg, parse_mode="HTML")
        logger.info("推薦發布：%s 資料更新，多 %s、撤回 %s", rec.get("trade_date"), summary.get("added"),
                    [w["stock_id"] for w in summary.get("withdrawn") or []])


def send_weekly_message(summary: dict, site_url: str) -> None:
    """本週籌碼補發：週五報告那則沒帶到（報告先發、行情或融資後來才到齊）才會走到這裡；
    發送成功才記錄，失敗下次排程重發。同一輪週五報告那則已經帶了（send_recommend_message 記過）就不發。"""
    weekly = summary.get("weekly_chips")
    if not weekly or notified_date() == weekly["date"]:
        return
    url = _report_url(site_url, weekly["date"]) + "#weekly"
    if send_telegram_message(compose_weekly_message(weekly, url), parse_mode="HTML"):
        mark_notified(weekly["date"])
        logger.info("每週籌碼報告：%s 已通知", weekly["date"])
    else:
        logger.warning("每週籌碼報告通知未成功送出，下次排程重發")


_MODE_LABELS = {"intraday": "盤中監控", "close": "收盤更新", "preopen": "推薦發布", "morning": "開盤前"}

_MORNING_SENT_PATH = _PROJECT_ROOT / "logs" / "morning_sent"
# 盤中排程今天跑了幾輪（2026-12-09 harness：12/08 電腦睡著、盤中整天沒跑，沒人發現）。正常一天約 34 輪（12/04 實測）。
_INTRADAY_RUNS_PATH = _PROJECT_ROOT / "logs" / "intraday_runs.json"
MIN_INTRADAY_RUNS = 25
LOW_COVERAGE = 0.9       # 一輪即時行情抓到不到股票池 9 成＝抓不全
MAX_LOW_RUNS = 5         # 一天抓不全超過這麼多輪就警告（2026-12-22：12/15 起每天大半輪只抓到 0～160 檔，只數輪數沒人發現）


def record_intraday_run(today: date, path: Path | None = None, got: int | None = None,
                        total: int | None = None) -> None:
    """盤中跑完 main.py 記一輪（換日重算）；got/total＝這輪即時行情抓到幾檔／股票池幾檔，抓不全另外計數。
    path 沒給用 _INTRADAY_RUNS_PATH（呼叫時才讀，測試才導得到 tmp）。"""
    path = path or _INTRADAY_RUNS_PATH
    try:
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        state = {}
    if state.get("date") != today.isoformat():
        state = {}
    low = state.get("low", 0) + (1 if total and (got or 0) < total * LOW_COVERAGE else 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"date": today.isoformat(), "count": state.get("count", 0) + 1, "low": low}),
                    encoding="utf-8")


def intraday_shortfall_message(today: date, path: Path | None = None) -> str | None:
    """收盤那輪檢查：盤中少於 MIN_INTRADAY_RUNS 輪 → 警告文字；夠就 None。"""
    path = path or _INTRADAY_RUNS_PATH
    try:
        state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError):
        state = {}
    today_state = state if state.get("date") == today.isoformat() else {}
    n, low = today_state.get("count", 0), today_state.get("low", 0)
    msgs = []
    if n < MIN_INTRADAY_RUNS:
        msgs.append(f"盤中排程今天只跑了 {n} 輪（正常約 34 輪，至少 {MIN_INTRADAY_RUNS} 輪）。"
                    "電腦可能睡著了或排程有問題，盤中網頁沒更新。")
    if low > MAX_LOW_RUNS:
        msgs.append(f"盤中即時行情今天有 {low} 輪抓不到股票池 9 成（mis 逾時）：盤中族群漲跌只算到抓到的股票，"
                    "查 logs/run.log「即時行情」。")
    return " ".join(msgs) or None


_MORNING_LATEST = dt_time(9, 0)  # 電腦睡過頭、排程補跑時已經開盤，開盤前訊息就沒用了


def run_morning(now: datetime, sent_path: Path = _MORNING_SENT_PATH) -> int:
    """開盤前訊息（2026-12-06 Cody）：交易日、09:00 前、今天還沒發過才發；發送成功才記錄，
    失敗由排程 08:15、08:30 的觸發重試（scripts/install_scheduler.ps1）。"""
    from notifications.research_due import reminders
    from notifications.morning_brief import build_morning_brief, compose_morning_message, tw_close
    from scrapers.taifex import fetch_night_session
    from scrapers.us_market import fetch_quotes

    today = now.date()
    if not is_trading_day(today) or now.time() > _MORNING_LATEST:
        logger.info("開盤前訊息：非交易日或已過 09:00，跳過")
        return 0
    try:
        if sent_path.read_text(encoding="utf-8").strip() == today.isoformat():
            logger.info("開盤前訊息：今天已發過")
            return 0
    except OSError:
        pass
    brief = build_morning_brief(today, fetch_night_session, fetch_quotes,
                                lambda: tw_close(db_path=str(_PROJECT_ROOT / "data" / "screener.db")))
    try:
        message = with_line_after_title(compose_morning_message(brief), settlement_line("today", today))
        sent = send_telegram_message("\n\n".join([message, *reminders(today)]))
    except TelegramConfigError as exc:
        logger.error("Telegram 設定缺失，無法通知：%s", exc)
        return 1
    if not sent:
        logger.warning("開盤前訊息未成功送出")
        return 1
    sent_path.write_text(today.isoformat(), encoding="utf-8")
    logger.info("開盤前訊息已發送（夜盤%s、美股 %d 檔）", "有" if brief.get("night") else "無",
                sum(1 for q in (brief.get("us") or {}).values() if q))
    return 0


def compose_failure_message(mode: str, error: str, duration_seconds: float) -> str:
    mode_label = _MODE_LABELS.get(mode, mode)
    minutes, seconds = divmod(round(duration_seconds), 60)
    return "\n".join([
        f"台股排程執行失敗｜{datetime.now().strftime('%H:%M')}", "",
        f"模式：{mode_label}", f"錯誤：{error}", f"執行時間：{minutes} 分 {seconds} 秒", "",
        "已保留 logs/scheduler.log", "網站未推送",
    ])


def _notify_failure(mode: str, error: str, duration_seconds: float) -> None:
    """統一送出「本次排程沒有正常完成」的失敗通知——main.py 非零退出、逾時、讀不到
    summary、通知組裝/發送階段例外，都算這一類，都要送這則訊息。不能讓使用者看到
    「完全沒收到訊息」，那個狀態跟「一切正常、沒東西要報告」從外部看不出差異
    （見 finding 7）。Telegram 設定缺失時退化成只記 log，不再往外拋例外。"""
    try:
        send_telegram_message(compose_failure_message(mode, error, duration_seconds))
    except TelegramConfigError:
        logger.error("執行失敗，且 Telegram 設定缺失，無法通知：%s", error)


_PUSH_FAILING_PATH = _PROJECT_ROOT / "logs" / "push_failing"


def notify_push_state(summary: dict, flag_path: Path = _PUSH_FAILING_PATH) -> str | None:
    """網站推送失敗發一次 Telegram，恢復時再發一次；中間每輪都失敗不重複發（盤中 10 分鐘一輪會洗版）。
    回傳發了哪一種（"failed"／"recovered"／None）。"""
    failed = summary.get("push_failed")
    if failed and not flag_path.exists():
        text = f"網站推送失敗（{summary.get('trade_date', '')}）：{failed}\n恢復時會再通知。"
        kind = "failed"
    elif not failed and summary.get("git_pushed") and flag_path.exists():
        text = "網站推送已恢復。"
        kind = "recovered"
    else:
        return None
    try:
        sent = send_telegram_message(text)
    except TelegramConfigError as exc:
        logger.error("Telegram 設定缺失，無法通知推送狀態：%s", exc)
        return None
    if not sent:
        return None  # 沒送到就不改旗標，下一輪再試
    if kind == "failed":
        flag_path.write_text(str(failed), encoding="utf-8")
    else:
        flag_path.unlink(missing_ok=True)
    return kind


_STUCK_NOTIFIED_PATH = _PROJECT_ROOT / "logs" / "scheduler.lock.notified"
_STUCK_LOCK_SEC = max(_TIMEOUTS.values()) + 600  # 比最長的一輪還久＝持鎖的程序卡住了


def _notify_if_lock_stuck(mode: str, lock: ExecutionLock,
                          notified_path: Path = _STUCK_NOTIFIED_PATH) -> bool:
    """鎖被同一個 PID 持有超過 _STUCK_LOCK_SEC 就發一次失敗通知（同一個 PID 只發一次，
    不然每 15 分鐘洗版）。只寫 log 的話排程停擺一整天都沒人知道（2026-11-04）。回傳有沒有發。"""
    age = lock.age_seconds()
    if lock.held_pid is None or age is None or age < _STUCK_LOCK_SEC:
        return False
    try:
        if notified_path.read_text(encoding="utf-8").strip() == str(lock.held_pid):
            return False
    except OSError:
        pass
    _notify_failure(mode, f"執行鎖被 PID {lock.held_pid} 持有已 {age / 3600:.1f} 小時，"
                          f"排程每一輪都跳過；請檢查卡住的程序", age)
    try:
        notified_path.write_text(str(lock.held_pid), encoding="utf-8")
    except OSError:
        pass
    return True


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in ("intraday", "close", "preopen", "morning", "test-notify"):
        print("Usage: python scripts/run_scheduled.py {intraday|close|preopen|morning|test-notify}")
        return 1
    mode = sys.argv[1]
    if mode == "morning":  # 不跑 main.py、不寫 DB，不用搶執行鎖
        return run_morning(datetime.now(), _MORNING_SENT_PATH)

    if mode == "test-notify":
        try:
            ok = send_telegram_message("台股排程通知測試 — 收到這則代表 Bot Token/Chat ID 設定正確。")
        except TelegramConfigError as exc:
            logger.error("test-notify 失敗：%s", exc)
            print(f"設定錯誤：{exc}")
            return 1
        print("已送出測試訊息" if ok else "發送失敗，詳見 logs/scheduler.log")
        return 0 if ok else 1

    now = datetime.now()
    if mode == "intraday" and not is_market_hours(now):
        logger.info("非盤中時間，%s 模式跳過", mode)
        return 0
    # preopen（推薦發布）不看交易日：週五的集保多半週末公布，週五的推薦要等它（2026-10-27 時間對齊）；資料沒到齊或已發布過時本身不做事
    if mode == "close" and not is_trading_day(now.date()):
        logger.info("非交易日，%s 模式跳過", mode)
        return 0

    if mode == "close":       # 收盤那輪先檢查盤中跑了幾輪（不管這輪成敗都要報）
        shortfall = intraday_shortfall_message(now.date())
        if shortfall:
            logger.warning(shortfall)
            try:
                send_telegram_message(shortfall)
            except Exception as exc:
                logger.error("盤中漏跑警告發送失敗：%s", exc)

    lock = ExecutionLock()
    if not acquire_with_wait(lock, _LOCK_WAIT_SEC.get(mode, 0)):
        logger.info("執行鎖持有中，本次跳過")
        _notify_if_lock_stuck(mode, lock)
        return 0

    try:
        started = datetime.now()
        # 執行前先清掉舊的 summary 檔：main.py 寫檔失敗時（Task 3 修復後這是 non-fatal，
        # main.py 仍會 exit 0）舊檔若還在，底下 load_summary() 會讀到上一次（甚至前一天）
        # 的內容，當成這次的新鮮結果去通知——刪掉後「寫檔失敗」才會正確表現成
        # 「summary is None」，走進本來就有的失敗通知分支（見 finding 5）。
        _SUMMARY_PATH.unlink(missing_ok=True)
        try:
            # 收盤模式在頁面 push 之後還要跑集保回補（新週 20-35 分）＋董監持股（38 分起跳），
            # 900 秒必砍、資料永遠存不進去，所以收盤放寬到 90 分鐘；盤中維持 15 分鐘。
            timeout = _TIMEOUTS[mode]
            result = run_with_retry(mode, str(_SUMMARY_PATH), timeout)
        except subprocess.TimeoutExpired as exc:
            duration = (datetime.now() - started).total_seconds()
            logger.error("main.py 執行逾時（超過 %s 秒）：%s", exc.timeout, exc)
            _notify_failure(mode, f"main.py 執行逾時（超過 {exc.timeout:.0f} 秒）", duration)
            return 1

        if result["returncode"] != 0:
            duration = (datetime.now() - started).total_seconds()
            error_msg = (result["stderr"] or "未知錯誤").strip().splitlines()[-1] if result["stderr"] else "main.py 執行失敗"
            _notify_failure(mode, error_msg, duration)
            logger.error("main.py 執行失敗（returncode=%d）：%s", result["returncode"], result["stderr"])
            return 1

        if mode == "intraday":
            _s = load_summary(str(_SUMMARY_PATH)) or {}
            record_intraday_run(datetime.now().date(), got=_s.get("realtime_got"), total=_s.get("realtime_total"))
        summary = load_summary(str(_SUMMARY_PATH))
        if summary is None:
            duration = (datetime.now() - started).total_seconds()
            logger.error("讀不到 summary JSON，跳過通知")
            _notify_failure(mode, "讀不到執行摘要（main.py可能執行失敗或摘要寫入失敗）", duration)
            return 1

        try:
            notify_push_state(summary)
            if mode == "intraday":
                prev_state = load_notification_state(str(_STATE_PATH))
                if should_notify_intraday(summary, prev_state):
                    sent_ok = False
                    try:
                        sent_ok = send_telegram_message(compose_intraday_message(summary))
                    except TelegramConfigError as exc:
                        logger.error("Telegram 設定缺失，無法通知：%s", exc)
                    if sent_ok:
                        save_notification_state(str(_STATE_PATH), {
                            "last_signal_hash": compute_signal_hash(summary),
                            "last_market_regime": summary.get("market_regime"),
                            "last_notified_at": datetime.now().isoformat(),
                        })
                    else:
                        # 發送失敗（設定缺失或 HTTP 錯誤/逾時）就不能更新 state——否則下次
                        # 排程算出同一個 signal hash，should_notify_intraday 會誤判成
                        # 「已經通知過」而永久吃掉這個警示，直到訊號本身改變為止（見 finding 4）。
                        logger.warning("Telegram 通知未成功送出，不更新 notification_state，下次會重試")
                else:
                    if not summary.get("warnings") and prev_state.get("last_signal_hash") != compute_signal_hash(summary):
                        # 異常解除就把記錄清掉，同一個異常之後再出現才會再通知
                        save_notification_state(str(_STATE_PATH), {**prev_state, "last_signal_hash": compute_signal_hash(summary)})
                    logger.info("盤中沒有新的資料異常，不通知")
            elif mode == "preopen":
                site_url = os.environ.get("SITE_URL", "https://coody0111.github.io/tw-sector-tracker/")
                try:
                    send_preopen_message(summary, site_url)
                    send_weekly_message(summary, site_url)
                except TelegramConfigError as exc:
                    logger.error("Telegram 設定缺失，無法通知：%s", exc)
            else:  # close
                site_url = os.environ.get("SITE_URL", "https://coody0111.github.io/tw-sector-tracker/")
                try:
                    try:
                        close_day = date.fromisoformat(str(summary.get("trade_date") or "")[:10])
                    except ValueError:
                        close_day = now.date()
                    send_close_message(summary, site_url, close_day)
                    # 個股推薦不在收盤發（當天籌碼還沒公布），改由 preopen（推薦發布）排程發
                except TelegramConfigError as exc:
                    logger.error("Telegram 設定缺失，無法通知：%s", exc)
        except Exception as exc:
            # 訊息組裝或發送階段任何未預期錯誤（例如 summary 欄位形狀跟預期不符造成的
            # KeyError）都不能讓例外原封不動炸出 main()——main.py 明明成功執行完了，
            # 使用者卻收不到任何通知、也看不出排程其實有問題。統一走 _notify_failure，
            # 讓這個分支的失敗行為跟其他失敗分支一致。
            duration = (datetime.now() - started).total_seconds()
            logger.error("通知組裝或發送階段發生未預期錯誤：%s", exc)
            _notify_failure(mode, str(exc), duration)
            return 1

        return 0
    finally:
        lock.release()


if __name__ == "__main__":
    from keep_awake import keep_awake  # 跑的期間電腦別睡（2026-12-08 排程被叫醒幾分鐘就睡回去）
    try:
        with keep_awake():
            code = main()
        sys.exit(code)
    except Exception:
        # 排程用 pythonw 跑，stderr 沒地方去——沒接住的例外要寫進 scheduler.log，不然閃退了也查不到
        logger.exception("run_scheduled 未預期錯誤，排程中止")
        sys.exit(1)
