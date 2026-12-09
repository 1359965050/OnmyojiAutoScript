# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from time import sleep
from datetime import datetime, time

from module.base.timer import Timer
from module.exception import TaskEnd
from module.logger import logger

from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_hunt_kirin, page_shikigami_records
from tasks.Component.GeneralBattle.general_battle import GeneralBattle
from tasks.Component.GeneralInvite.general_invite import GeneralInvite
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.Hunt.assets import HuntAssets


class ScriptTask(GeneralBattle, GeneralInvite, GameUi, SwitchSoul, HuntAssets):
    KIRIN_START_TIME = time(6, 0)
    HUNT_END_TIME = time(23, 0)

    def run(self):
        if not self.check_datetime():
            raise TaskEnd('Hunt')
        con = self.config.hunt.hunt_config
        if con.kirin_group_team != '-1,-1':
            self.goto_page(page_shikigami_records)
            self.run_switch_soul(con.kirin_group_team)

        self.goto_page(page_hunt_kirin)
        self.kirin()
        sleep(1)

        self.plan_next_kirin()
        raise TaskEnd('Hunt')

    def check_datetime(self) -> bool:
        """
        检查日期和时间：狩猎战（麒麟）仅周一至周四 6:00-23:00 执行，非有效时间自动延后至下一个有效起始点。
        """
        now = datetime.now()
        day_of_week = now.weekday()

        if day_of_week > 3:
            logger.info('Today is not Kirin day, schedule next Monday 06:00')
            self.custom_next_run(task='Hunt', custom_time=self.KIRIN_START_TIME, time_delta=7 - day_of_week)
            raise TaskEnd('Hunt')

        logger.info('Today is the Kirin day')
        if now.time() < self.KIRIN_START_TIME:
            self.custom_next_run(task='Hunt', custom_time=self.KIRIN_START_TIME, time_delta=0)
            raise TaskEnd('Hunt')
        if now.time() >= self.HUNT_END_TIME:
            self.plan_next_kirin(now)
            raise TaskEnd('Hunt')
        return True

    def plan_next_kirin(self, now: datetime | None = None):
        """安排下一次麒麟狩猎（周一~周三延至次日 6 点，周四延至下周一 6 点）。"""
        now = now or datetime.now()
        day_of_week = now.weekday()
        delta = 1 if day_of_week < 3 else (7 - day_of_week)
        logger.info(f'Schedule next Kirin hunt in {delta} day(s) at 06:00')
        self.custom_next_run(task='Hunt', custom_time=self.KIRIN_START_TIME, time_delta=delta)

    def kirin(self):
        logger.hr('麒麟狩猎', 2)
        kirin_timer = Timer(30).start()
        while 1:
            if kirin_timer.reached():
                logger.warning('Hunt kirin enter timeout')
                return
            self.screenshot()
            if self.appear(self.I_PREPARE_HIGHLIGHT):
                break
            if self.appear_then_click(self.I_UI_CONFIRM, interval=0.9):
                continue
            if self.appear_then_click(self.I_KIRIN_CHALLAGE, interval=1.5):
                continue
            if self.appear(self.I_KIRIN_END):
                # 今日已挑战
                logger.warning('Today have already challenged the Kirin')
                self.ui_click_until_disappear(self.I_UI_BACK_YELLOW)
                return
        logger.info('Start battle')
        self.run_general_battle(
            self.config.hunt.kirin_battle_config,
            battle_key="hunt_kirin",
            exit_matcher=page_hunt_kirin,
        )


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device
    c = Config('oas1')
    d = Device(c)
    t = ScriptTask(c, d)
    t.screenshot()

    t.run()
