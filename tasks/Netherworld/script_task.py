# This Python file uses the following encoding: utf-8
"""阴界之门独立任务执行入口。"""
from time import sleep
from datetime import datetime, time

from module.base.timer import Timer
from module.exception import TaskEnd
from module.logger import logger

from tasks.Component.GeneralBattle.general_battle import GeneralBattle
from tasks.Component.GeneralInvite.general_invite import GeneralInvite
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.page import page_hunt, page_shikigami_records
from tasks.Netherworld.assets import NetherworldAssets


class ScriptTask(GeneralBattle, GeneralInvite, GameUi, SwitchSoul, NetherworldAssets):
    NETHERWORLD_START_TIME = time(17, 0)
    NETHERWORLD_END_TIME = time(23, 0)

    def run(self):
        if not self.check_datetime():
            raise TaskEnd('Netherworld')
        con = self.config.netherworld.netherworld_config
        if con.netherworld_group_team != '-1,-1':
            self.goto_page(page_shikigami_records)
            self.run_switch_soul(con.netherworld_group_team)

        self.goto_page(page_hunt)
        self.netherworld()
        sleep(1)

        self.plan_next_netherworld()
        raise TaskEnd('Netherworld')

    def check_datetime(self) -> bool:
        """
        检查日期和时间：阴界之门仅周五至周日 17:00-23:00 执行，非有效时间自动延后至下一个有效起始点。
        """
        now = datetime.now()
        day_of_week = now.weekday()

        if day_of_week < 4:
            logger.info('Today is not Netherworld day, schedule this Friday 17:00')
            self.custom_next_run(task='Netherworld', custom_time=self.NETHERWORLD_START_TIME, time_delta=4 - day_of_week)
            raise TaskEnd('Netherworld')

        logger.info('Today is the Netherworld day')
        if now.time() < self.NETHERWORLD_START_TIME:
            self.custom_next_run(task='Netherworld', custom_time=self.NETHERWORLD_START_TIME, time_delta=0)
            raise TaskEnd('Netherworld')
        if now.time() >= self.NETHERWORLD_END_TIME:
            self.plan_next_netherworld(now)
            raise TaskEnd('Netherworld')
        return True

    def plan_next_netherworld(self, now: datetime | None = None):
        """安排下一次阴界之门（周五/周六延至次日 17 点，周日延至下周五 17 点）。"""
        now = now or datetime.now()
        day_of_week = now.weekday()
        delta = (4 - day_of_week) if day_of_week < 4 else (1 if day_of_week < 6 else 5)
        logger.info(f'Schedule next Netherworld in {delta} day(s) at 17:00')
        self.custom_next_run(task='Netherworld', custom_time=self.NETHERWORLD_START_TIME, time_delta=delta)

    def netherworld(self):
        logger.hr('阴界之门', 2)
        nw_timer = Timer(30).start()
        while 1:
            if nw_timer.reached():
                logger.warning('Hunt netherworld enter timeout')
                return
            self.screenshot()
            if self.is_in_room(False):
                self.screenshot()
                if not self.appear(self.I_FIRE):
                    continue
                self.click_fire()
                break

            if self.appear_then_click(self.I_NW, interval=0.9):
                continue
            if self.appear_then_click(self.I_UI_CONFIRM, interval=0.9):
                continue
            if self.appear_then_click(self.I_NW_CHALLAGE, interval=1.5):
                continue
            if self.appear(self.I_NW_DONE):
                # 今日已挑战
                logger.warning('Today have already challenged the Netherworld')
                self.ui_click_until_disappear(self.I_UI_BACK_RED)
                return
        logger.info('Start battle')
        self.run_general_battle(
            self.config.netherworld.netherworld_battle_config,
            battle_key="hunt_netherworld",
            exit_matcher=page_hunt,
        )


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device
    c = Config('oas1')
    d = Device(c)
    t = ScriptTask(c, d)
    t.screenshot()

    t.run()
