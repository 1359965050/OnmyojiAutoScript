# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import time
import numpy as np
from module.atom.click import RuleClick
from module.base.timer import Timer
from module.exception import RequestHumanTakeover, GameTooManyClickError, GameStuckError
from module.logger import logger
from tasks.GameUi.assets import GameUiAssets
from tasks.GameUi.chess_battle import ChessBattleNavigationMixin
from tasks.Restart.assets import RestartAssets
from tasks.base_task import BaseTask
from module.device.handle import EmulatorFamily

# 登录期间 MPay 弹窗“关掉又重弹”的容忍上限，超过则交由重启流程重建
DESKTOP_MPAY_CLOSE_LIMIT = 5


def find_desktop_login_popup(target_pid: int | None = None) -> int:
    """
    按类名 MPAY_LOGIN 查找网易通行证登录独立顶层弹窗。
    网易 MPay 弹窗采用 DirectUI 绘制，无子控件且独立于游戏主窗口渲染表面。
    """
    import sys
    if sys.platform != 'win32':
        return 0
    from win32gui import EnumWindows, GetClassName, IsWindow, IsWindowVisible
    from win32process import GetWindowThreadProcessId

    found_hwnd = 0

    def enum_cb(hwnd, param):
        nonlocal found_hwnd
        try:
            if not IsWindow(hwnd) or not IsWindowVisible(hwnd):
                return True
            if GetClassName(hwnd) == 'MPAY_LOGIN':
                if target_pid:
                    _, win_pid = GetWindowThreadProcessId(hwnd)
                    if win_pid == target_pid:
                        found_hwnd = hwnd
                        return False
                else:
                    found_hwnd = hwnd
                    return False
        except Exception:
            pass
        return True

    # pywin32 在回调返回 False 中止枚举或遇到受保护系统窗口时会抛 pywintypes.error
    try:
        EnumWindows(enum_cb, None)
    except Exception:
        pass
    return found_hwnd


def confirm_desktop_login_popup(hwnd: int, wait: float = 10.0) -> bool:
    """
    向 MPay 弹窗注入回车键（VK_RETURN）确认默认的“进入游戏”，并轮询等待弹窗销毁或隐藏。
    DirectUI 弹窗后台鼠标消息无响应，但键盘回车消息可直接触发默认确定按钮。
    """
    import time
    from win32api import SendMessage
    from win32con import WM_KEYDOWN, WM_KEYUP, VK_RETURN
    from win32gui import IsWindow, IsWindowVisible

    logger.info(f"Found MPay login popup (hwnd={hwnd}), sending VK_RETURN to enter game...")
    deadline = time.time() + wait
    while time.time() < deadline:
        if not IsWindow(hwnd) or not IsWindowVisible(hwnd):
            logger.info("MPay login popup confirmed closed.")
            return True
        try:
            SendMessage(hwnd, WM_KEYDOWN, VK_RETURN, 0)
            SendMessage(hwnd, WM_KEYUP, VK_RETURN, 0)
        except Exception as e:
            logger.debug(f"Send VK_RETURN to MPay popup failed: {e}")
        time.sleep(1.0)
    return not IsWindow(hwnd) or not IsWindowVisible(hwnd)


class LoginService(
    ChessBattleNavigationMixin,
    BaseTask,
    RestartAssets,
    GameUiAssets,
):
    character: str

    def __init__(self, *wargs, **kwargs):
        super().__init__(*wargs, **kwargs)
        self.character = self.config.restart.login_character_config.character
        self.O_LOGIN_SPECIFIC_SERVE.keyword = self.character

    def _app_handle_login(self) -> bool:
        """
        最终是在庭院界面
        :return:
        """
        logger.hr('应用登录')
        self.device.stuck_record_add('LOGIN_CHECK')

        confirm_timer = Timer(1.5, count=2).start()
        orientation_timer = Timer(10)
        skip_login_animation = True
        skip_click_mx_cnt = 5
        login_success = False
        anim_skip_first_wait = True
        mpay_popup_handled = 0

        def _desktop_target_pid() -> int | None:
            hwnd = getattr(self.device, 'screenshot_handle_num', 0)
            if not hwnd:
                return None
            try:
                from win32gui import IsWindow
                from win32process import GetWindowThreadProcessId
                if IsWindow(hwnd):
                    _, pid = GetWindowThreadProcessId(hwnd)
                    return pid or None
            except Exception:
                return None
            return None

        def _handle_desktop_login_popup() -> bool:
            nonlocal mpay_popup_handled
            if getattr(self.device, 'emulator_family', None) != EmulatorFamily.FAMILY_WINDOWS_CLIENT:
                return False
            target_pid = _desktop_target_pid()
            mpay_hwnd = find_desktop_login_popup(target_pid=target_pid)
            if not mpay_hwnd:
                return False
            mpay_popup_handled += 1
            if mpay_popup_handled > DESKTOP_MPAY_CLOSE_LIMIT:
                raise GameStuckError(
                    f'Desktop MPay login popup reappeared more than {DESKTOP_MPAY_CLOSE_LIMIT} times'
                )
            if not confirm_desktop_login_popup(mpay_hwnd):
                if not find_desktop_login_popup(target_pid=target_pid):
                    return True
                raise GameStuckError('Desktop MPay login popup cannot be closed')
            self.device.sleep(0.8)
            confirm_timer.reset()
            return True

        if hasattr(self.device, 'bring_to_front'):
            self.device.bring_to_front()

        while True:
            # 桌面客户端网易通行证 MPay 弹窗检测与直连穿透（带重弹上限熔断）
            if _handle_desktop_login_popup():
                continue

            if not login_success and orientation_timer.reached():
                self.device.get_orientation()
                orientation_timer.reset()

            self.screenshot()
            # 截图与窗口枚举存在竞态，截图后复检一次避免 MPay 刚弹出进入图像识别
            if _handle_desktop_login_popup():
                continue

            # 游戏启动初期或场景切换可能存在纯黑屏加载阶段，避免在未完成渲染时过早触发 OCR 或误操作
            if hasattr(self.device, 'image') and self.device.image is not None:
                if float(np.mean(self.device.image)) < 12:
                    logger.info('Game window is loading (black screen), waiting for rendering...')
                    time.sleep(0.5)
                    continue

            if self.appear_then_click(
                self.I_RETURN_CHESS_CANCEL,
                interval=0.8,
            ):
                logger.info(
                    'Detected return chess dialog, canceled to enter result flow'
                )
                self.device.sleep(0.5)
                self.return_to_chess_lobby()
                confirm_timer.reset()
                continue

            if self.appear_then_click(self.I_CANCEL_BATTLE, interval=0.8):
                logger.info('Cancel continue battle')
                continue
            if self.appear(self.I_CHECK_MAIN, interval=0.2) and not self.appear(self.I_MAIN_GOTO_SHIKIGAMI_RECORDS):
                logger.info('The main had already appeared, but shikigami records had not yet appeared')
                skip_login_animation = False
                if self.click(self.C_LOGIN_SCROLL_CLOSE_AREA, interval=2):
                    continue
            if self.appear(self.I_MAIN_GOTO_SHIKIGAMI_RECORDS, interval=0.2):
                if confirm_timer.reached():
                    logger.info('Login to main confirm (shikigami records button appears)')
                    break
            else:
                confirm_timer.reset()
            if self.appear(self.I_MAIN_GOTO_SHIKIGAMI_RECORDS, interval=0.5):
                logger.info('Login success: shikigami records button appears')
                login_success = True
                skip_login_animation = False
                continue
            if self.appear(self.I_HARVEST_ZIDU, interval=1):
                x, y, w, h = self.I_HARVEST_ZIDU.roi_front
                close_click = RuleClick(
                    roi_front=(max(0, x - 200), max(0, y - 200), w, h),
                    roi_back=(max(0, x - 200), max(0, y - 200), w, h),
                    name="CLOSE_ZIDU",
                )
                if self.click(close_click, interval=2):
                    logger.info('Close zidu')
                continue
            if self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=2.5):
                logger.info('Soul overflow confirm')
                continue
            if self.appear_then_click(self.I_LOGIN_LOAD_DOWN, interval=1):
                logger.info('Download inbetweening')
                continue
            if self.appear_then_click(self.I_WATCH_VIDEO_CANCEL, interval=0.6):
                logger.info('Close video')
                continue
            if self.appear_then_click(self.I_LOGIN_RED_CLOSE, interval=0.6):
                logger.info('Close red close')
                continue
            if self.appear_then_click(self.I_LOGIN_YELLOW_CLOSE, interval=0.6):
                logger.info('Close yellow close')
                continue
            if self.appear_then_click(self.I_LOGIN_LOGIN_GOTO_BIND_PHONE):
                bind_timer = Timer(10).start()
                while True:
                    if bind_timer.reached():
                        logger.warning("Close bind phone dialog timeout")
                        break
                    self.screenshot()
                    if self.appear_then_click(self.I_LOGIN_LOGIN_CANCEL_BIND_PHONE):
                        logger.info("Close bind phone")
                        break
                continue
            from tasks.Component.GeneralInvite.assets import GeneralInviteAssets as gia
            if self.appear_then_click(gia.I_I_REJECT, interval=0.8):
                logger.info("reject invites")
                continue
            if self.appear_then_click(self.I_LOGIN_LOGIN_ONMYOJI_GENIE):
                logger.info("click onmyoji genie")
                continue
            if self.appear(self.I_LOGIN_SPECIFIC_SERVE, interval=0.6) \
                    and self.ocr_appear_click(self.O_LOGIN_SPECIFIC_SERVE, interval=0.6):
                serve_timer = Timer(15).start()
                while True:
                    if serve_timer.reached():
                        logger.warning("Wait specific serve confirm disappear timeout")
                        break
                    self.screenshot()
                    if self.appear(self.I_LOGIN_SPECIFIC_SERVE):
                        self.click(self.C_LOGIN_ENSURE_LOGIN_CHARACTER_IN_SAME_SVR, interval=2)
                        continue
                    break
                logger.info('login specific user')
                continue

            if self.appear(self.I_CREATE_ACCOUNT):
                logger.warning('Appear create account')
                raise GameStuckError('Appear create account')

            if self.appear(self.I_CHARACTARS, interval=1):
                logger.info('误入区服设置')
                self.device.click(x=106, y=535)
                continue

            if self.appear(self.I_EARLY_SERVER) and self.appear_then_click(self.I_EARLY_SERVER_CANCEL):
                logger.info('Cancel switch from early server to normal server')
                continue

            # 已进入庭院或登录成功后，不再执行任何登录/进入游戏逻辑
            if not login_success and not self.appear(self.I_CHECK_MAIN):
                def _enter_game_via_ocr() -> bool:
                    if not self.ocr_appear_click(self.O_LOGIN_ENTER_GAME, interval=2):
                        return False
                    logger.info('Click enter game via OCR')
                    self.wait_until_appear(self.I_LOGIN_SPECIFIC_SERVE, True, wait_time=3, log_level='info')
                    return True

                is_login_select_page = (
                    self.appear(self.I_LOGIN_8)
                    or self.appear(self.I_LOGIN_16)
                    or self.appear(self.I_LOGIN_CADPA_RIGHT)
                    or self.appear(self.I_LOGIN_CADPA_RIGHT_16)
                )
                # 检测到适龄提示图标后，立即终止登录动画逻辑
                if is_login_select_page or skip_click_mx_cnt <= 0:
                    skip_login_animation = False

                if skip_login_animation:
                    # 若已处于选区界面（例如新版客户端或弹窗刚关闭），直接点进入游戏，避免误触发动画盲点
                    if _enter_game_via_ocr():
                        skip_login_animation = False
                        continue

                    if anim_skip_first_wait:
                        logger.info('Wait 2s before checking LOGIN_ANIMATION_SKIP...')
                        time.sleep(2.0)
                        anim_skip_first_wait = False
                        self.screenshot()

                    if self.ocr_appear_click(self.O_LOGIN_ANIMATION_SKIP, interval=3):  # 点击跳过登录动画
                        continue
                    if self.ocr_appear_click(self.O_LOGIN_SKIP_1, interval=3):  # 点击屏幕跳过
                        continue
                    is_win_client = (getattr(self.device, 'emulator_family', None) == EmulatorFamily.FAMILY_WINDOWS_CLIENT)
                    if is_win_client:
                        if self.click_foreground(self.C_LOGIN_ANIMATION_CENTER, interval=3.0):
                            skip_click_mx_cnt -= 1
                    else:
                        if self.click(self.C_LOGIN_ANIMATION_CENTER, interval=3.5):  # 点击安全区域触发跳过显示或跳过CG
                            skip_click_mx_cnt -= 1
                else:
                    # 选区界面：优先使用 OCR 点击金色【进入游戏】按钮
                    if _enter_game_via_ocr():
                        continue

                    # 若在选区界面检测到适龄提示（兼容 8+/16+ 与左右位置），点击进入游戏
                    if (self.appear(self.I_LOGIN_8, interval=2.5)
                            or self.appear(self.I_LOGIN_16, interval=2.5)
                            or self.appear(self.I_LOGIN_CADPA_RIGHT, interval=2.5)
                            or self.appear(self.I_LOGIN_CADPA_RIGHT_16, interval=2.5)):
                        logger.info('Click screen to enter game on server select page')
                        self.device.click(x=636, y=595, control_name='login_enter_game_fallback')
                        continue

        return login_success

    def app_handle_login(self) -> bool:
        self.device.stuck_record_clear()
        self.device.click_record_clear()
        try:
            self._app_handle_login()
            return True
        except (GameTooManyClickError, GameStuckError) as e:
            logger.warning(e)
            self.device.app_stop()
            self.device.app_start()

        logger.critical('Login failed')
        logger.critical('Onmyoji server may be under maintenance, or you may lost network connection')
        raise RequestHumanTakeover

    def set_specific_usr(self, character: str):
        self.character = character
        self.O_LOGIN_SPECIFIC_SERVE.keyword = character
