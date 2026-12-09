# -*- coding: utf-8 -*-
"""狩猎战（Hunt）与阴界之门（Netherworld）拆分配置及时间窗口回归测试。"""
import unittest
from datetime import datetime, time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from module.config.config_menu import ConfigMenu
from module.config.config_model import ConfigModel
from module.exception import TaskEnd
from tasks.Hunt import script_task as hunt_module
from tasks.Hunt.config import Hunt
from tasks.Hunt.script_task import ScriptTask as HuntTask
from tasks.Netherworld import script_task as netherworld_module
from tasks.Netherworld.config import Netherworld
from tasks.Netherworld.script_task import ScriptTask as NetherworldTask


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls._fixed_now


class TestHuntAndNetherworldSplit(unittest.TestCase):
    def test_menu_and_configs_are_split_under_guild(self):
        menu = ConfigMenu().menu
        self.assertIn('Hunt', menu['Guild'])
        self.assertIn('Netherworld', menu['Guild'])

        model = ConfigModel()

        hunt_groups = model.script_task('Hunt')
        self.assertNotIn('hunt_time', hunt_groups)
        self.assertNotIn('netherworld_battle_config', hunt_groups)
        self.assertEqual([item['name'] for item in hunt_groups['hunt_config']], ['kirin_group_team'])
        self.assertNotIn('server_update', [item['name'] for item in hunt_groups['scheduler']])

        nw_groups = model.script_task('Netherworld')
        self.assertEqual([item['name'] for item in nw_groups['netherworld_config']], ['netherworld_group_team'])
        self.assertNotIn('server_update', [item['name'] for item in nw_groups['scheduler']])
        self.assertNotIn('lock_team_enable', [item['name'] for item in nw_groups['netherworld_battle_config']])

        # 兼容历史 hunt 配置反序列化，且强制 server_update 固定为 09:00:00
        legacy_hunt = Hunt(
            scheduler={'enable': True, 'server_update': '19:00:00'},
            hunt_time={'kirin_time': '09:00:00', 'netherworld_time': '19:00:00'},
            hunt_config={'kirin_group_team': '1,2', 'netherworld_group_team': '3,4'},
        )
        self.assertEqual(legacy_hunt.hunt_config.kirin_group_team, '1,2')
        self.assertEqual(legacy_hunt.scheduler.server_update, time(9, 0, 0))

        nw = Netherworld(scheduler={'server_update': '20:00:00'}, netherworld_battle_config={'continuous_battle': False})
        self.assertEqual(nw.scheduler.server_update, time(9, 0, 0))
        self.assertTrue(nw.netherworld_battle_config.continuous_battle)

    def _make_hunt_task(self) -> HuntTask:
        task = object.__new__(HuntTask)
        task.custom_next_run = MagicMock()
        task.config = SimpleNamespace(hunt=Hunt())
        return task

    def _make_nw_task(self) -> NetherworldTask:
        task = object.__new__(NetherworldTask)
        task.custom_next_run = MagicMock()
        task.config = SimpleNamespace(netherworld=Netherworld())
        return task

    def test_hunt_kirin_schedule_mon_to_thu_6_to_23(self):
        task = self._make_hunt_task()

        # 周一 05:30 -> 当日 06:00
        _FrozenDatetime._fixed_now = datetime(2026, 11, 30, 5, 30, 0)  # Monday
        with patch.object(hunt_module, 'datetime', _FrozenDatetime):
            with self.assertRaises(TaskEnd):
                task.check_datetime()
        task.custom_next_run.assert_called_once_with(task='Hunt', custom_time=time(6, 0), time_delta=0)

        # 周一 06:00 / 周四 22:59 -> 窗口内返回 True
        task.custom_next_run.reset_mock()
        for dt in (datetime(2026, 11, 30, 6, 0, 0), datetime(2026, 12, 3, 22, 59, 0)):
            _FrozenDatetime._fixed_now = dt
            with patch.object(hunt_module, 'datetime', _FrozenDatetime):
                self.assertTrue(task.check_datetime())
        task.custom_next_run.assert_not_called()

        # 周四 23:00 -> 延至下周一 (+4天) 06:00
        _FrozenDatetime._fixed_now = datetime(2026, 12, 3, 23, 0, 0)  # Thursday
        with patch.object(hunt_module, 'datetime', _FrozenDatetime):
            with self.assertRaises(TaskEnd):
                task.check_datetime()
        task.custom_next_run.assert_called_once_with(task='Hunt', custom_time=time(6, 0), time_delta=4)

        # 周五 18:00 (非麒麟日) -> 延至下周一 (+3天) 06:00
        task.custom_next_run.reset_mock()
        _FrozenDatetime._fixed_now = datetime(2026, 12, 4, 18, 0, 0)  # Friday
        with patch.object(hunt_module, 'datetime', _FrozenDatetime):
            with self.assertRaises(TaskEnd):
                task.check_datetime()
        task.custom_next_run.assert_called_once_with(task='Hunt', custom_time=time(6, 0), time_delta=3)

    def test_netherworld_schedule_fri_to_sun_17_to_23(self):
        task = self._make_nw_task()

        # 周一 18:00 (非阴界日) -> 延至本周五 (+4天) 17:00
        _FrozenDatetime._fixed_now = datetime(2026, 11, 30, 18, 0, 0)  # Monday
        with patch.object(netherworld_module, 'datetime', _FrozenDatetime):
            with self.assertRaises(TaskEnd):
                task.check_datetime()
        task.custom_next_run.assert_called_once_with(task='Netherworld', custom_time=time(17, 0), time_delta=4)

        # 周五 16:59 -> 当日 17:00
        task.custom_next_run.reset_mock()
        _FrozenDatetime._fixed_now = datetime(2026, 12, 4, 16, 59, 0)  # Friday
        with patch.object(netherworld_module, 'datetime', _FrozenDatetime):
            with self.assertRaises(TaskEnd):
                task.check_datetime()
        task.custom_next_run.assert_called_once_with(task='Netherworld', custom_time=time(17, 0), time_delta=0)

        # 周五 17:00 / 周日 22:59 -> 窗口内返回 True
        task.custom_next_run.reset_mock()
        for dt in (datetime(2026, 12, 4, 17, 0, 0), datetime(2026, 12, 6, 22, 59, 0)):
            _FrozenDatetime._fixed_now = dt
            with patch.object(netherworld_module, 'datetime', _FrozenDatetime):
                self.assertTrue(task.check_datetime())
        task.custom_next_run.assert_not_called()

        # 周日 23:00 -> 延至下周五 (+5天) 17:00
        _FrozenDatetime._fixed_now = datetime(2026, 12, 6, 23, 0, 0)  # Sunday
        with patch.object(netherworld_module, 'datetime', _FrozenDatetime):
            with self.assertRaises(TaskEnd):
                task.check_datetime()
        task.custom_next_run.assert_called_once_with(task='Netherworld', custom_time=time(17, 0), time_delta=5)


if __name__ == '__main__':
    unittest.main()
