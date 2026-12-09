# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import cv2
from numpy import frombuffer, uint8, array, random
import numpy as np
import time

from math import dist
import ctypes
from ctypes import c_long, byref, POINTER, Structure, wintypes
from contextlib import contextmanager, nullcontext
from functools import cached_property
from win32gui import (GetWindowText, EnumWindows, FindWindow, FindWindowEx,
                      IsWindow, GetWindowRect, GetWindowDC, DeleteObject,
                      SetForegroundWindow, IsWindowVisible, GetDC, ReleaseDC, GetParent,
                      EnumChildWindows, ClientToScreen, ScreenToClient, WindowFromPoint, GetAncestor,
                      ShowWindow, IsIconic, SetWindowPos, GetForegroundWindow,
                      GetClientRect, GetWindowLong)
from win32con import (SRCCOPY, DESKTOPHORZRES, DESKTOPVERTRES, WM_LBUTTONUP,
                      WM_LBUTTONDOWN, WM_ACTIVATE, WA_ACTIVE, MK_LBUTTON,
                      WM_NCHITTEST, WM_SETCURSOR, HTCLIENT, WM_MOUSEMOVE,
                      WM_PARENTNOTIFY, WM_MOUSEACTIVATE, WM_MOUSEWHEEL,
                      WM_SETFOCUS, WM_CAPTURECHANGED, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, GA_ROOT,
                      SW_RESTORE, SW_SHOW, SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE, HWND_BOTTOM,
                      GWL_STYLE, GWL_EXSTYLE, HWND_TOP, SWP_SHOWWINDOW)
from win32ui import CreateDCFromHandle, CreateBitmap
from win32api import GetSystemMetrics, SendMessage, MAKELONG, PostMessage, SetCursorPos, mouse_event


# DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)


@contextmanager
def dpi_awareness():
    """
    临时把当前线程切到 Per-Monitor V2 DPI 感知，退出时恢复原上下文。
    OAS 进程自身未声明 DPI 感知，GDI 调用默认被系统虚拟化成逻辑像素。
    桌面客户端按物理像素原生渲染，因此在感知上下文里测绘与截图能拿到 1:1 完整的物理像素画面。
    """
    user32 = ctypes.windll.user32
    previous = None
    try:
        previous = user32.SetThreadDpiAwarenessContext(_PER_MONITOR_AWARE_V2)
    except (AttributeError, OSError):
        pass
    try:
        yield
    finally:
        if previous:
            try:
                user32.SetThreadDpiAwarenessContext(previous)
            except (AttributeError, OSError):
                pass


def _window_total_size(width: int, height: int, style: int, ex_style: int) -> tuple[int, int]:
    """用 user32.AdjustWindowRectEx 计算包含标题栏/边框的窗口总尺寸 (w, h)"""
    user32 = ctypes.windll.user32

    class RECT(Structure):
        _fields_ = [('left', c_long), ('top', c_long), ('right', c_long), ('bottom', c_long)]

    user32.AdjustWindowRectEx.argtypes = [POINTER(RECT), c_long, c_long, c_long]
    user32.AdjustWindowRectEx.restype = wintypes.BOOL
    rect = RECT(0, 0, width, height)
    user32.AdjustWindowRectEx(byref(rect), style, False, ex_style)
    return rect.right - rect.left, rect.bottom - rect.top


from module.base.cBezier import BezierTrajectory, human_track
from module.exception import RequestHumanTakeover, ScriptError
from module.base.decorator import Config, del_cached_property
from module.base.timer import timer
from module.logger import logger
from module.device.handle import Handle, window_scale_rate, EmulatorFamily




class Window(Handle):

    # 桌面模式后台鼠标移动：每 N 像素取一个轨迹点并限制点数上限，使长距离移动耗时与距离解耦
    DESKTOP_MOVE_STEP = 60
    DESKTOP_MOVE_MAX_POINTS = 12

    def __init__(self, *args, **kwargs):
        logger.info("Window init")
        super().__init__(*args, **kwargs)

    def _pick_hwnd(self, *, prefer_control: bool = False, allow_root: bool = False) -> int:
        if prefer_control:
            handles = getattr(self, 'control_handle_list', None)
            if handles:
                return handles[0]
        if allow_root:
            root_num = getattr(getattr(self, 'root_node', None), 'num', 0)
            if root_num:
                return root_num
        return getattr(self, 'screenshot_handle_num', 0)

    def _ensure_valid_hwnd(self, *, prefer_control: bool = False, allow_root: bool = False) -> int:
        """获取有效窗口句柄，失效时尝试重新初始化一次。"""
        hwnd = self._pick_hwnd(prefer_control=prefer_control, allow_root=allow_root)
        if not hwnd or not IsWindow(hwnd):
            if hasattr(self, 'init_handle'):
                self.init_handle()
            hwnd = self._pick_hwnd(prefer_control=prefer_control, allow_root=allow_root)
        return hwnd if hwnd and IsWindow(hwnd) else 0

    def _get_client_size(self, hwnd: int, dpi_aware: bool = False) -> tuple[int, int]:
        """读取客户区宽高，失败返回 (0, 0)。"""
        ctx = dpi_awareness() if dpi_aware else nullcontext()
        try:
            with ctx:
                rect = GetClientRect(hwnd)
            return rect[2] - rect[0], rect[3] - rect[1]
        except Exception:
            return 0, 0

    def screenshot_window_background(self):
        """
        后台截屏（强化版：具备 GDI 严格零泄漏保障、最小化防护与句柄动态自愈）
        :return: np.ndarray (RGB)
        """
        handle = self._ensure_valid_hwnd()
        if not handle:
            raw_handle = getattr(self, 'screenshot_handle_num', 0)
            logger.warning(f"Screenshot handle {raw_handle} is invalid, re-initializing handle...")
            raise ScriptError(f"Cannot capture screen: window handle {raw_handle} is invalid")

        # 检查是否处于最小化（缩小到任务栏）
        if IsIconic(handle):
            self.ensure_window_restored(handle)

        is_windows_client = (self.emulator_family == EmulatorFamily.FAMILY_WINDOWS_CLIENT)
        widthScreen, heightScreen = (
            self._get_client_size(handle, dpi_aware=True) if is_windows_client else self.screenshot_size
        )

        # 窗口尺寸异常/最小化检测与保护
        if widthScreen <= 0 or heightScreen <= 0:
            logger.warning(f"Window size invalid ({widthScreen}x{heightScreen}), window may be minimized. Attempting refresh...")
            if IsIconic(handle):
                self.ensure_window_restored(handle)
            elif hasattr(self, 'init_handle'):
                self.init_handle()
            widthScreen, heightScreen = (
                self._get_client_size(handle, dpi_aware=True) if is_windows_client else self.screenshot_size
            )
            if widthScreen <= 0 or heightScreen <= 0:
                # 兜底返回 1280x720 全黑帧，避免 GDI 创建 0 尺寸位图引发致命崩溃
                return np.zeros((720, 1280, 3), dtype=np.uint8)

        hwndDc = None
        mfcDc = None
        saveDc = None
        saveBitMap = None
        oldBitMap = None

        try:
            dpi_ctx = dpi_awareness() if is_windows_client else nullcontext()
            with dpi_ctx:
                # 使用 GetDC 获取客户区 DC，与 GetClientRect 测量的客户区尺寸一一对应，避免包含标题栏与边框
                hwndDc = GetDC(handle)
                if not hwndDc:
                    raise ScriptError(f"Failed to obtain window DC for handle {handle}")
                mfcDc = CreateDCFromHandle(hwndDc)
                saveDc = mfcDc.CreateCompatibleDC()
                saveBitMap = CreateBitmap()
                saveBitMap.CreateCompatibleBitmap(mfcDc, widthScreen, heightScreen)
                oldBitMap = saveDc.SelectObject(saveBitMap)
                saveDc.BitBlt((0, 0), (widthScreen, heightScreen), mfcDc, (0, 0), SRCCOPY)
                signedIntsArray = saveBitMap.GetBitmapBits(True)

            # 解析图像缓冲区为 RGB 矩阵
            imgSrceen = frombuffer(signedIntsArray, dtype='uint8')
            imgSrceen.shape = (heightScreen, widthScreen, 4)
            imgSrceen = cv2.cvtColor(imgSrceen, cv2.COLOR_BGR2RGB)

            # 针对 Windows 桌面版保障标准 1280x720 资产对齐
            if is_windows_client and (widthScreen != 1280 or heightScreen != 720):
                imgSrceen = cv2.resize(imgSrceen, (1280, 720), interpolation=cv2.INTER_AREA)

            return imgSrceen
        finally:
            # 严格确保所有 GDI 对象成对释放，杜绝长时间运行下的 GDI 句柄泄漏
            if saveDc is not None:
                if oldBitMap is not None:
                    try:
                        saveDc.SelectObject(oldBitMap)
                    except Exception:
                        pass
                try:
                    saveDc.DeleteDC()
                except Exception:
                    pass
            if saveBitMap is not None:
                try:
                    DeleteObject(saveBitMap.GetHandle())
                except Exception:
                    pass
            # CreateDCFromHandle 仅包装 GetDC 返回的共享 DC，不可调用 DeleteDC，应通过 ReleaseDC 归还
            mfcDc = None
            if hwndDc is not None:
                try:
                    ReleaseDC(handle, hwndDc)
                except Exception:
                    pass

    def desktop_client_size_virtual(self, hwnd: int = 0) -> tuple[int, int]:
        """返回桌面客户端客户区在 Windows DPI 虚拟化空间下的尺寸 (width, height)"""
        h = hwnd or self._pick_hwnd(prefer_control=True)
        if not h or not IsWindow(h):
            return (1280, 720)
        w, height = self._get_client_size(h)
        return (w, height) if w > 0 and height > 0 else (1280, 720)

    def desktop_message_coord(self, x: float, y: float, hwnd: int = 0) -> tuple[int, int]:
        """
        把资产坐标（标准 1280x720）换算成 Windows 窗口消息坐标（lParam）。
        截图在 DPI 感知上下文内取得（物理像素 1280x720）；
        SendMessage/PostMessage 由 Python 发出时会被系统按虚拟化空间解释。
        """
        virt_w, virt_h = self.desktop_client_size_virtual(hwnd)
        return int(round(x * virt_w / 1280.0)), int(round(y * virt_h / 720.0))

    def desktop_window_set_size(
        self,
        width: int = 1280,
        height: int = 720,
        log_if_matched: bool = True,
    ) -> bool:
        """
        检测桌面客户端客户区物理尺寸，非 1280x720 时用 SetWindowPos 自动校准到目标物理尺寸。
        在 DPI 感知上下文内完成，确保客户区物理像素恰为 1280x720，与模板资产 1:1 对应。
        """
        hwnd = self._ensure_valid_hwnd(prefer_control=True)
        if not hwnd:
            return False

        with dpi_awareness():
            # 最小化或最大化窗口无法直接通过 SetWindowPos 收敛到 1280x720，先恢复为普通窗口
            if IsIconic(hwnd):
                self.ensure_window_restored(hwnd)
            else:
                try:
                    if ctypes.windll.user32.IsZoomed(hwnd):
                        ShowWindow(hwnd, SW_RESTORE)
                        time.sleep(0.08)
                except Exception:
                    pass

            last_client_size: tuple[int, int] | None = None
            for attempt in range(5):
                if not IsWindow(hwnd):
                    return False
                try:
                    rect = GetClientRect(hwnd)
                    cw, ch = rect[2] - rect[0], rect[3] - rect[1]
                except Exception:
                    return False

                if cw == width and ch == height:
                    del_cached_property(self, 'screenshot_size')
                    if attempt > 0 or log_if_matched:
                        logger.info(f"Desktop client size matches target: {width}x{height}")
                    return True

                if last_client_size == (cw, ch):
                    logger.warning(
                        f"Desktop client size unchanged at {cw}x{ch}, stop calibration "
                        f"(target physical {width}x{height})"
                    )
                    break
                last_client_size = (cw, ch)

                try:
                    wrect = GetWindowRect(hwnd)
                    win_w, win_h = wrect[2] - wrect[0], wrect[3] - wrect[1]
                except Exception:
                    win_w, win_h = 0, 0

                if cw > 0 and ch > 0 and win_w >= cw and win_h >= ch:
                    # 直接用当前真实边框厚度 (win - client) + 目标客户区宽高，避免与 AdjustWindowRectEx 叠加导致大小震荡
                    total_w = width + (win_w - cw)
                    total_h = height + (win_h - ch)
                else:
                    style = GetWindowLong(hwnd, GWL_STYLE)
                    ex_style = GetWindowLong(hwnd, GWL_EXSTYLE)
                    total_w, total_h = _window_total_size(width, height, style, ex_style)

                try:
                    SetWindowPos(hwnd, HWND_TOP, 0, 0, total_w, total_h, SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
                    time.sleep(0.1)
                except Exception as e:
                    logger.warning(f"desktop_window_set_size SetWindowPos failed: {e}")
                    del_cached_property(self, 'screenshot_size')
                    return False

            try:
                rect = GetClientRect(hwnd)
                cw, ch = rect[2] - rect[0], rect[3] - rect[1]
            except Exception:
                cw, ch = 0, 0
            del_cached_property(self, 'screenshot_size')
            logger.info(f"Desktop client calibrated size: {cw}x{ch} (target physical {width}x{height})")
            return (cw == width and ch == height)

    @property
    def control_handle_list(self) -> list:
        """
        不同的模拟器需要的子句柄不同
        mumu模拟器的控制需要 根窗口和第一个子窗口
        雷电模拟器只需要TheRender窗口
        夜神模拟器
        :return:
        """
        if '_control_handle_list' in self.__dict__:
            return self._control_handle_list
        result = []
        root_num = getattr(getattr(self, 'root_node', None), 'num', 0) or getattr(self, 'screenshot_handle_num', 0)
        if not root_num:
            return result
        if self.emulator_family == EmulatorFamily.FAMILY_WINDOWS_CLIENT:
            result.append(root_num)
            return result
        elif self.emulator_family == EmulatorFamily.FAMILY_MUMU:
            result.append(root_num)
            if getattr(getattr(self, 'root_node', None), 'children', None):
                result.append(self.root_node.children[0].num)
            return result
        return result

    @control_handle_list.setter
    def control_handle_list(self, value: list) -> None:
        self._control_handle_list = value

    @cached_property
    def mumu_head_height(self):
        """
        不同mumu模拟器的头部高度不同
        :return:
        """
        if not getattr(self, 'control_handle_list', None):
            return 0
        father_win_Rect = GetWindowRect(self.control_handle_list[0])
        father_height: int = father_win_Rect[3] - father_win_Rect[1]  # 下y - 上y 计算高度
        if len(self.control_handle_list) > 1:
            children_win_Rect = GetWindowRect(self.control_handle_list[1])
            children_height: int = children_win_Rect[3] - children_win_Rect[1]  # 下y - 上y 计算高度
            height = father_height - children_height
        else:
            height = 0
        if int(height * self.window_scale_rate) == 37:
            # 说明是mumu模拟器 不做处理
            pass
        if int(height * self.window_scale_rate) == 45:
            # 说明是mumu12模拟器 不做处理
            pass
        logger.info(f"Mumu emulator head height: {height}")
        return height

    def ensure_window_restored(self, hwnd: int = None) -> bool:
        """
        检查窗口是否处于最小化状态（缩小到任务栏）。
        若处于最小化状态，DirectX 渲染管线与 Win32 客户区消息路由会被操作系统挂起，
        此时必须恢复窗口才能继续进行后台截图与控制。
        自动执行 SW_RESTORE 唤醒窗口，并将游戏窗口放置在其他活动窗口底层（HWND_BOTTOM），
        避免抢占用户当前工作焦点。
        """
        hwnd = hwnd or getattr(self, 'screenshot_handle_num', 0)
        if not hwnd or not IsWindow(hwnd):
            return False

        if not IsIconic(hwnd):
            return True

        logger.warning(f"Window [{hwnd}] is minimized (缩小到任务栏). Auto-restoring window to resume background rendering and input...")
        try:
            fg_hwnd = GetForegroundWindow()
            ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.08)

            if fg_hwnd and fg_hwnd != hwnd and IsWindow(fg_hwnd):
                try:
                    SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                    SetForegroundWindow(fg_hwnd)
                except Exception:
                    pass

            del_cached_property(self, 'screenshot_size')
            return True
        except Exception as e:
            logger.warning(f"Failed to restore minimized window {hwnd}: {e}")
            return False

    def bring_to_front(self) -> bool:
        """
        激活并将游戏主窗口置于桌面最前台（穿透 Windows ASFW 限制）
        """
        hwnd = self._ensure_valid_hwnd()
        if not hwnd:
            logger.warning("bring_to_front: Window handle is invalid")
            return False

        try:
            import ctypes
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32

            # 1. 恢复最小化窗口或确保可见
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            else:
                user32.ShowWindow(hwnd, 5)  # SW_SHOW

            # 2. 调用 Windows 系统级强制前台切换
            user32.SwitchToThisWindow(hwnd, True)

            # 3. 模拟按下/释放 Alt 键以穿透 Windows SetForegroundWindow 跨进程焦点限制
            user32.keybd_event(0x12, 0, 0, 0)  # VK_MENU down
            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
            user32.keybd_event(0x12, 0, 2, 0)  # VK_MENU up

            # 4. 若当前前台仍未切换，使用 AttachThreadInput 补足绑定
            fg_hwnd = user32.GetForegroundWindow()
            if fg_hwnd != hwnd:
                fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
                cur_tid = kernel32.GetCurrentThreadId()
                if fg_tid and fg_tid != cur_tid:
                    user32.AttachThreadInput(cur_tid, fg_tid, True)
                    user32.SetForegroundWindow(hwnd)
                    user32.BringWindowToTop(hwnd)
                    user32.AttachThreadInput(cur_tid, fg_tid, False)

            logger.info(f"Window [{hwnd}] brought to foreground.")
            return True
        except Exception as e:
            logger.warning(f"bring_to_front failed: {e}")
            return False

    def click_window_foreground(self, x: int, y: int, fast: bool = False) -> None:
        """
        前台物理模拟点击（基于真实屏幕绝对坐标与硬件级鼠标事件驱动，用于穿透 CEF/Webview 等模态控件）
        :param x: 1280x720 资产 X 坐标
        :param y: 1280x720 资产 Y 坐标
        :param fast: 是否极速点击
        """
        hwnd = self._ensure_valid_hwnd()
        if not hwnd:
            logger.warning("click_window_foreground: Window handle is invalid")
            return

        self.bring_to_front()

        target_x, target_y = self.desktop_message_coord(x, y, hwnd)

        try:
            screen_x, screen_y = ClientToScreen(hwnd, (target_x, target_y))
            SetCursorPos((screen_x, screen_y))
            time.sleep(0.04)
            press_time = random.uniform(0.05, 0.10) if not fast else random.uniform(0.02, 0.04)
            mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            time.sleep(press_time)
            mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        except Exception as e:
            logger.warning(f"click_window_foreground error: {e}")

    def _resolve_windows_client_control_hwnd(self) -> int:
        """获取并校验桌面客户端控制窗口句柄，必要时自动恢复最小化状态。"""
        hwnd = self._ensure_valid_hwnd(prefer_control=True, allow_root=True)
        if not hwnd:
            return 0
        if IsIconic(hwnd):
            self.ensure_window_restored(hwnd)
        return hwnd

    def move_desktop_window_message(self, x: int, y: int, hwnd: int | None = None) -> None:
        """桌面客户端后台鼠标移动：沿拟人轨迹从上一落点移到 (x, y) 刷新悬停状态。"""
        hwnd = hwnd or self._resolve_windows_client_control_hwnd()
        if not hwnd:
            return
        start = getattr(self, '_desktop_cursor', None)
        target = (int(round(x)), int(round(y)))

        def post_move(px: int, py: int) -> None:
            tx, ty = self.desktop_message_coord(px, py, hwnd)
            try:
                PostMessage(hwnd, WM_MOUSEMOVE, 0, MAKELONG(tx, ty))
            except Exception:
                pass

        if start is None or start == target:
            post_move(target[0], target[1])
            self._desktop_cursor = target
            return
        trace = human_track(start, target, interval=self.DESKTOP_MOVE_STEP)
        if len(trace) > self.DESKTOP_MOVE_MAX_POINTS:
            step = len(trace) / self.DESKTOP_MOVE_MAX_POINTS
            trace = [trace[int(i * step)] for i in range(self.DESKTOP_MOVE_MAX_POINTS)]
        for px, py in trace:
            post_move(px, py)
        post_move(target[0], target[1])
        self._desktop_cursor = target

    def click_window_message(self, x: int, y: int, fast: bool = False):
        """

        :param x:
        :param y:
        :param fast:
        :return:
        """
        if self.emulator_family == EmulatorFamily.FAMILY_WINDOWS_CLIENT:
            hwnd = self._resolve_windows_client_control_hwnd()
            if not hwnd:
                logger.warning("click_window_message: Window handle is invalid")
                return

            self.move_desktop_window_message(x, y, hwnd)
            target_x, target_y = self.desktop_message_coord(x, y, hwnd)

            # 让后台窗口消息循环先处理完排队的悬停移动消息，避免在按键按下期间将移动轨迹误识别为拖拽/滑动
            time.sleep(0.015)

            press_time = random.uniform(0.025, 0.045) if not fast else random.uniform(0.015, 0.030)
            clickPos = MAKELONG(target_x, target_y)

            # 同步确保光标处于点击位置
            try:
                SendMessage(hwnd, WM_MOUSEMOVE, 0, clickPos)
            except Exception:
                pass

            SendMessage(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, clickPos)
            time.sleep(press_time)
            SendMessage(hwnd, WM_LBUTTONUP, 0, clickPos)
            try:
                SendMessage(hwnd, WM_CAPTURECHANGED, 0, 0)
                PostMessage(hwnd, WM_MOUSEMOVE, 0, clickPos)
            except Exception:
                pass
            return

        x = int(round(x))
        y = int(round(y))
        if fast:
            press_time: float = (random.randint(10, 40)) / 1000.0
        else:
            press_time: float = (random.randint(100, 200)) / 1000.0
        emulator_type = len(self.control_handle_list)
        if emulator_type == 2:  # mumu模拟器
            SendMessage(self.control_handle_list[0], WM_ACTIVATE, WA_ACTIVE, 0)  # 激活窗口
            # SendMessage(self.control_handle_list[1], WM_ACTIVATE, WA_ACTIVE, 0)  # 激活窗口
            # SendMessage(self.control_handle_list[0], WM_LBUTTONDOWN, 0, MAKELONG(x, y+self.mumu_head_height))  # 模拟鼠标按下 先是父窗口 上面的框高度是57
            # mumu12模拟器 V3.5.16 之后后可以用下面的方式
            SendMessage(self.control_handle_list[1], WM_LBUTTONDOWN, 0, MAKELONG(x, y))
            time.sleep(press_time)
            SendMessage(self.control_handle_list[1], WM_LBUTTONUP, 0, MAKELONG(x, y))  # 模拟鼠标弹起 后是子窗口
        elif emulator_type > 2:  # 夜神模拟器
            SendMessage(self.control_handle_list[0], WM_LBUTTONDOWN, 0, MAKELONG(x, y))  # 模拟鼠标按下 先是父窗口 上面的框高度是57
            SendMessage(self.control_handle_list[1], WM_LBUTTONDOWN, 0, MAKELONG(x, y))
            SendMessage(self.control_handle_list[2], WM_LBUTTONDOWN, 0, MAKELONG(x, y))
            SendMessage(self.control_handle_list[3], WM_LBUTTONDOWN, 0, MAKELONG(x, y))
            time.sleep(press_time)
            SendMessage(self.control_handle_list[3], WM_LBUTTONUP, 0, MAKELONG(x, y))  # 模拟鼠标弹起 后是子窗口
        elif emulator_type == 1:  # 雷电模拟器
            clickPos = MAKELONG(x, y)
            SendMessage(self.control_handle_list[0], WM_LBUTTONDOWN, 0, clickPos)
            time.sleep(press_time)
            SendMessage(self.control_handle_list[0], WM_LBUTTONUP, 0, clickPos)

    def long_click_window_message(self, x: int, y: int, duration: float):
        """

        :param x:
        :param y:
        :param duration: 持续时间 单位秒
        :return:
        """
        if self.emulator_family == EmulatorFamily.FAMILY_WINDOWS_CLIENT:
            hwnd = self._resolve_windows_client_control_hwnd()
            if not hwnd:
                logger.warning("long_click_window_message: Window handle is invalid")
                return

            self.move_desktop_window_message(x, y, hwnd)
            target_x, target_y = self.desktop_message_coord(x, y, hwnd)
            clickPos = MAKELONG(target_x, target_y)
            PostMessage(hwnd, WM_LBUTTONDOWN, MK_LBUTTON, clickPos)
            time.sleep(duration)
            PostMessage(hwnd, WM_LBUTTONUP, 0, clickPos)
            try:
                SendMessage(hwnd, WM_CAPTURECHANGED, 0, 0)
                PostMessage(hwnd, WM_MOUSEMOVE, 0, clickPos)
            except Exception:
                pass
            return

        x = int(round(x))
        y = int(round(y))

        emulator_type = len(self.control_handle_list)
        if self.emulator_family == EmulatorFamily.FAMILY_MUMU:  # mumu模拟器
            SendMessage(self.control_handle_list[1], WM_ACTIVATE, WA_ACTIVE, 0)  # 激活窗口
            # SendMessage(self.control_handle_list[0], WM_LBUTTONDOWN, 0, MAKELONG(x, y+self.mumu_head_height))  # 模拟鼠标按下 先是父窗口 上面的框高度是57
            SendMessage(self.control_handle_list[1], WM_LBUTTONDOWN, 0, MAKELONG(x, y))
            time.sleep(duration)  # 长按时间1000ms-1500ms
            SendMessage(self.control_handle_list[1], WM_LBUTTONUP, 0, MAKELONG(x, y))  # 模拟鼠标弹起 后是子窗口
        elif emulator_type > 2:  # 夜神模拟器
            SendMessage(self.control_handle_list[0], WM_LBUTTONDOWN, 0, MAKELONG(x, y))  # 模拟鼠标按下 先是父窗口 上面的框高度是57
            SendMessage(self.control_handle_list[1], WM_LBUTTONDOWN, 0, MAKELONG(x, y))
            SendMessage(self.control_handle_list[2], WM_LBUTTONDOWN, 0, MAKELONG(x, y))
            SendMessage(self.control_handle_list[3], WM_LBUTTONDOWN, 0, MAKELONG(x, y))
            time.sleep(duration)  # 长按时间1000ms-1500ms
            SendMessage(self.control_handle_list[3], WM_LBUTTONUP, 0, MAKELONG(x, y))  # 模拟鼠标弹起 后是子窗口
        elif emulator_type == 1:  # 雷电模拟器
            clickPos = MAKELONG(x, y)
            SendMessage(self.control_handle_list[0], WM_LBUTTONDOWN, 0, clickPos)  # 模拟鼠标按下
            time.sleep(duration)  # 长按时间1000ms-1500ms
            SendMessage(self.control_handle_list[0], WM_LBUTTONUP, 0, clickPos)  # 模拟鼠标弹起

    # @timer
    def swipe_window_message(self, startPos: list, endPos: list) -> None:
        """
        后台滑动
        :param startPos:
        :param endPos:
        :return:
        """
        # 生成的坐标点列表
        interval: int = 10  # 每次移动的间隔时间
        trace: list = human_track(startPos, endPos, interval=interval)

        # 使用生成的点列表进行拖拽
        handleNum = self._get_emulator_control_handle()
        if not handleNum:
            logger.warning("swipe_window_message: no valid control handle")
            return
        is_windows_client = (self.emulator_family == EmulatorFamily.FAMILY_WINDOWS_CLIENT)
        if is_windows_client:
            self.move_desktop_window_message(startPos[0], startPos[1], handleNum)
            trace = [list(self.desktop_message_coord(pt[0], pt[1], handleNum)) for pt in trace]

        # 激活窗口
        # SendMessage(self.control_handle_list[0], WM_PARENTNOTIFY, WM_LBUTTONDOWN, tmpPos)
        # SendMessage(self.control_handle_list[0], WM_MOUSEACTIVATE, WM_LBUTTONDOWN, tmpPos)
        # PostMessage(handleNum, WM_ACTIVATE, WA_ACTIVE, 0)

        # 先移动到第一个点
        tmpPos = MAKELONG(trace[0][0], trace[0][1])
        SendMessage(handleNum, WM_NCHITTEST, 0, tmpPos)
        SendMessage(handleNum, WM_SETCURSOR, handleNum, MAKELONG(HTCLIENT, WM_LBUTTONDOWN))
        PostMessage(handleNum, WM_LBUTTONDOWN, MK_LBUTTON if is_windows_client else 0, tmpPos)

        # 一点一点移动鼠标
        manual_control: int = 3  # 手动控制最后几个点的数量
        total_len: int = len(trace)
        for index, pos in enumerate(trace):
            lparam = MAKELONG(pos[0], pos[1])
            PostMessage(handleNum, WM_MOUSEMOVE, MK_LBUTTON, lparam)
            if manual_control >= total_len - index:
                time.sleep(0.08)
            else:
                time.sleep((interval + random.randint(-2, 2)) / 1000.0)

        # 最后释放鼠标
        time.sleep(0.05)
        end_lparam = MAKELONG(trace[-1][0], trace[-1][1])
        PostMessage(handleNum, WM_LBUTTONUP, 0, end_lparam)
        if is_windows_client:
            try:
                SendMessage(handleNum, WM_CAPTURECHANGED, 0, 0)
            except Exception:
                pass
            self._desktop_cursor = (int(round(endPos[0])), int(round(endPos[1])))

    def swipe_vector_window_message2(self, startPos: list, endPos: list) -> None:
        """
        后台滑动, 直线滑动
        :param startPos:
        :param endPos:
        :return:
        """
        # 生成的坐标点列表
        interval: int = 8  # 每次移动的间隔时间
        numberList: int = int(dist(startPos, endPos) / (1.5 * interval))  # 表示每毫秒移动1.5个像素点， 总的时间除以每个点10ms就得到总的点的个数

        def generate_points(start_pos: list, end_pos: list, number: int) -> list:
            # 确定两点之间的步长
            step_x = (end_pos[0] - start_pos[0]) / (number + 1)
            step_y = (end_pos[1] - start_pos[1]) / (number + 1)
            # 生成中间点坐标列表
            points = []
            for i in range(number):
                x = start_pos[0] + step_x * (i + 1)
                y = start_pos[1] + step_y * (i + 1)
                points.append((x, y))
            # 添加起始点和最终点到列表中
            points.insert(0, tuple(start_pos))
            points.append(tuple(end_pos))
            return points

        trace: list = generate_points(start_pos=startPos, end_pos=endPos, number=numberList)

        # 使用生成的点列表进行拖拽
        handleNum = self._get_emulator_control_handle()
        if not handleNum:
            logger.warning("swipe_vector_window_message2: no valid control handle")
            return
        PostMessage(handleNum, WM_ACTIVATE, WA_ACTIVE, 0)  # 激活窗口
        # 先移动到第一个点
        tmpPos = MAKELONG(int(round(trace[0][0])), int(round(trace[0][1])))
        SendMessage(handleNum, WM_NCHITTEST, 0, tmpPos)
        SendMessage(handleNum, WM_SETCURSOR, handleNum, MAKELONG(HTCLIENT, WM_LBUTTONDOWN))
        PostMessage(handleNum, WM_LBUTTONDOWN, MK_LBUTTON, tmpPos)
        # 一点一点移动鼠标
        for pos in trace:
            tmpPos = MAKELONG(int(round(pos[0])), int(round(pos[1])))
            PostMessage(handleNum, WM_MOUSEMOVE, MK_LBUTTON, tmpPos)
            time.sleep((interval + random.randint(-2, 2)) / 1000.0)
        # 最后释放鼠标
        tmpPos = MAKELONG(int(round(trace[-1][0])), int(round(trace[-1][1])))
        PostMessage(handleNum, WM_LBUTTONUP, 0, tmpPos)

    def _get_emulator_control_handle(self) -> int:
        """
        统一解析窗口控制消息的目标句柄，兼容桌面客户端与各类模拟器句柄树结构。
        """
        handles = getattr(self, 'control_handle_list', None) or []
        if self.emulator_family == EmulatorFamily.FAMILY_WINDOWS_CLIENT:
            hwnd = handles[0] if handles else getattr(self, 'screenshot_handle_num', 0)
            if hwnd and IsIconic(hwnd):
                self.ensure_window_restored(hwnd)
            return hwnd
        if self.emulator_family == EmulatorFamily.FAMILY_MUMU:
            if len(handles) >= 2:
                return handles[1]
            return handles[0] if handles else getattr(self, 'screenshot_handle_num', 0)
        if len(handles) > 3:
            return handles[3]
        if len(handles) == 2:
            return handles[1]
        if handles:
            return handles[0]
        return getattr(self, 'screenshot_handle_num', 0)

    def scroll_window_message(self, x: int, y: int, delta: int=-120) -> None:
        """
        弃置
        https://github.com/runhey/OnmyojiAutoScript/issues/43
        :param x:
        :param y:
        :param delta:
        :return:
        """
        wparam = MAKELONG(0, delta)
        lparam = MAKELONG(x, y)
        handle_num = self._get_emulator_control_handle()
        if not handle_num:
            logger.warning("scroll_window_message: no valid control handle")
            return

        SetForegroundWindow(handle_num)
        time.sleep(2)
        # SendMessage(handle_num, WM_SETFOCUS, 0, 0)
        # SendMessage(handle_num, WM_ACTIVATE, WA_ACTIVE, 0)
        # SendMessage(handle_num, WM_MOUSEACTIVATE, WM_LBUTTONDOWN, lparam)


        SendMessage(handle_num, WM_NCHITTEST, 0, lparam)
        SendMessage(handle_num, WM_SETCURSOR, handle_num, lparam)
        PostMessage(handle_num, WM_MOUSEMOVE, 0, lparam)
        self.click_window_message(x, y)

        for i in range(5):
            PostMessage(handle_num, WM_SETCURSOR, handle_num, lparam)
            PostMessage(handle_num, WM_MOUSEMOVE, 0, lparam)
            PostMessage(handle_num, WM_MOUSEWHEEL, wparam, lparam)
            time.sleep(0.5)
        # 抄网上的
        # SendMessage(handle_num, WM_NCHITTEST, 0, lparam)





if __name__ == "__main__":
    w = Window(config='oas1')
    # img = w.screenshot_window_background()
    # handle = 459852
    # wparam = MAKELONG(0, -120)
    # lparam = MAKELONG(300, 300)
    # PostMessage(handle, WM_MOUSEWHEEL, wparam, lparam)

    w.long_click_window_message(142, 310, 1.5)


