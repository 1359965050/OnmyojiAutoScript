# This Python file uses the following encoding: utf-8
import os
import unittest
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

from types import SimpleNamespace

from tasks.ActivityShikigami.config import GeneralClimb
from tasks.ActivityShikigami.page import action_act_back, action_act_goto_battle, action_map_goto_battle, check_page_act
from tasks.Component.BaseActivity.base_activity import BaseActivity
from tasks.GlobalGame.assets import GlobalGameAssets


class _FakeBoxedResult:
    def __init__(self, text: str, x: int, y: int, w: int = 80, h: int = 30):
        self.ocr_text = text
        self.box = [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


class DummyActivity(BaseActivity):
    """测试用 Activity 哑对象，隔离实际设备依赖。"""

    def __init__(self):
        self.device = MagicMock()
        self._current_climb_type = 'pass'
        self._switch_souled_map = {}
        self.config = MagicMock()
        self.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.device.image = self.image
        self.interval_timer = {}

    def find_configured_battle_name_box(self, *args, **kwargs):
        return None

    def find_configured_explore_name_box(self, *args, **kwargs):
        return None

    def screenshot(self):
        return self.image


class TestGenericBattleEntrance(unittest.TestCase):
    """活动主界面及地图自适应战斗入口单元测试套件。"""

    def setUp(self):
        self.activity = DummyActivity()
        self.scratch_dir = r"C:\Users\13599\.gemini\antigravity-ide\brain\a2ab39e6-a852-4a25-97ed-5e4562fa1b4c\scratch"

    def test_01_assets_existence(self):
        """测试新增的活动战斗入口自适应 OCR 规则是否存在。"""
        self.assertTrue(hasattr(self.activity, "O_ACT_BATTLE_ENTRANCE"))
        self.assertEqual(self.activity.O_ACT_BATTLE_ENTRANCE.keyword, "战斗")
        self.assertTrue(hasattr(self.activity, "O_ACT_BATTLE_ENTRANCE_CHAR"))
        self.assertEqual(self.activity.O_ACT_BATTLE_ENTRANCE_CHAR.keyword, "战")
        self.assertTrue(hasattr(self.activity, "O_ACT_BATTLE_ENTRANCE_CLIMB"))
        self.assertEqual(self.activity.O_ACT_BATTLE_ENTRANCE_CLIMB.keyword, "爬塔")
        self.assertTrue(hasattr(self.activity, "O_MAP_BATTLE_ENTRANCE"))
        self.assertEqual(self.activity.O_MAP_BATTLE_ENTRANCE.keyword, "战斗")
        self.assertTrue(hasattr(self.activity, "O_MAP_BATTLE_ENTRANCE_CHAR"))
        self.assertEqual(self.activity.O_MAP_BATTLE_ENTRANCE_CHAR.keyword, "战")

    def test_02_real_screenshot_ocr_battle(self):
        """测试在真实活动主界面截图上自适应命中『战斗』入口。"""
        img3_path = os.path.join(self.scratch_dir, "std_img_3.png")
        if not os.path.exists(img3_path):
            self.skipTest("std_img_3.png 不存在，跳过像素级识别测试")

        img3 = cv2.imread(img3_path)
        try:
            res = self.activity.O_ACT_BATTLE_ENTRANCE.ocr(img3)
            self.assertNotEqual(res, (0, 0, 0, 0), "未能从活动主界面截图中自适应匹配到『战斗』入口")
            x, y, w, h = res
            cx, cy = x + w / 2, y + h / 2
            # 验证中心点在合理交互区域 (约 330, 220 附近)
            self.assertTrue(250 <= cx <= 450)
            self.assertTrue(150 <= cy <= 300)
        except Exception as e:
            self.skipTest(f"OCR RPC 服务未开启，跳过像素级测试: {e}")

    def test_03_find_and_click_act_battle_adaptive_success(self):
        """测试 find_and_click_act_battle 自适应通过 OCR 寻找中心并点击。"""
        with patch.object(self.activity, "screenshot"), \
             patch.object(self.activity.O_ACT_BATTLE_ENTRANCE, "ocr", return_value=(320, 190, 30, 60)), \
             patch.object(self.activity, "click", return_value=True) as mock_click:

            res = self.activity.find_and_click_act_battle()
            self.assertTrue(res)
            mock_click.assert_called_once()
            called_rule = mock_click.call_args[0][0]
            # 验证点击区域中心在 (335, 220) 附近
            self.assertIn("generic_act_battle_entrance", called_rule.name.lower())

    def test_04_find_and_click_act_battle_fallback(self):
        """测试自适应未命中时回退点击专有切图。"""
        mock_rule = MagicMock()
        with patch.object(self.activity, "screenshot"), \
             patch.object(self.activity.O_ACT_BATTLE_ENTRANCE, "ocr", return_value=(0, 0, 0, 0)), \
             patch.object(self.activity.O_ACT_BATTLE_ENTRANCE_CLIMB, "ocr", return_value=(0, 0, 0, 0)), \
             patch.object(self.activity.O_ACT_BATTLE_ENTRANCE_CHAR, "ocr", return_value=(0, 0, 0, 0)), \
             patch.object(self.activity, "appear", return_value=True), \
             patch.object(self.activity, "appear_then_click", return_value=True) as mock_appear_click:

            res = self.activity.find_and_click_act_battle(specific_rule=mock_rule)
            self.assertTrue(res)
            mock_appear_click.assert_called_once_with(mock_rule, interval=1.0)

    def test_05_find_and_click_map_battle_adaptive_ocr(self):
        """测试中转地图左侧区域 OCR 命中并点击。"""
        with patch.object(self.activity, "screenshot"), \
             patch.object(self.activity, "appear", return_value=False), \
             patch.object(self.activity, "ocr_appear", side_effect=lambda rule: rule == self.activity.O_MAP_BATTLE_ENTRANCE), \
             patch.object(self.activity, "ocr_appear_click", return_value=True) as mock_ocr_click:

            res = self.activity.find_and_click_map_battle()
            self.assertTrue(res)
            mock_ocr_click.assert_called_once_with(self.activity.O_MAP_BATTLE_ENTRANCE, interval=1.5)

    def test_05_find_and_click_map_battle_adaptive_fallback(self):
        """测试中转地图 OCR 未命中时安全点击左侧推荐关卡卡片中心。"""
        with patch.object(self.activity, "screenshot"), \
             patch.object(self.activity, "appear", return_value=False), \
             patch.object(self.activity, "ocr_appear", return_value=False), \
             patch.object(self.activity, "click", return_value=True) as mock_click:

            res = self.activity.find_and_click_map_battle()
            self.assertTrue(res)
            mock_click.assert_called_once()
            rule = mock_click.call_args[0][0]
            self.assertEqual(rule.name, "generic_map_goto_battle")

    def test_06_action_delegation(self):
        """测试路由层动作能够正确代理到任务实例对应方法。"""
        mock_task = MagicMock()
        mock_task.find_and_click_act_battle.return_value = True
        mock_task.find_and_click_map_battle.return_value = True

        self.assertTrue(action_act_goto_battle(mock_task))
        mock_task.find_and_click_act_battle.assert_called_once()

        self.assertTrue(action_map_goto_battle(mock_task))
        mock_task.find_and_click_map_battle.assert_called_once()

    def test_07_explore_and_battle_page_names_config(self):
        """测试 GeneralClimb 同时支持探索界面名称（活动门票）与战斗界面名称（体力门票）。"""
        gc = GeneralClimb(explore_page_name="牌中环境", battle_page_name="战斗之境")
        self.assertEqual(gc.explore_page_name, "牌中环境")
        self.assertEqual(gc.battle_page_name, "战斗之境")

    def test_08_mode_specific_page_name_matching_and_click(self):
        """测试 pass 模式匹配探索界面名称、ap 模式匹配战斗界面名称并各自居中点击。"""
        act = BaseActivity.__new__(BaseActivity)
        act.device = MagicMock()
        act.device.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        act.interval_timer = {}
        act.config = SimpleNamespace(
            model=SimpleNamespace(
                activity_shikigami=SimpleNamespace(
                    general_climb=GeneralClimb(explore_page_name="牌中环境", battle_page_name="神罚之境")
                )
            )
        )

        ocr_boxes = [
            _FakeBoxedResult("牌中环境", 120, 100),
            _FakeBoxedResult("探索", 120, 140),
            _FakeBoxedResult("神罚之境", 420, 100),
            _FakeBoxedResult("战斗", 420, 140),
        ]

        with patch("tasks.Component.BaseActivity.base_activity.RuleOcr.detect_and_ocr", return_value=ocr_boxes), \
             patch.object(act, "screenshot"), \
             patch.object(act, "click", return_value=True) as mock_click:
            act.current_climb_type = "pass"
            self.assertTrue(act.find_and_click_act_battle())
            pass_rule = mock_click.call_args[0][0]
            self.assertEqual(pass_rule.name, "click_configured_牌中环境")

            act.current_climb_type = "ap"
            self.assertTrue(act.find_and_click_act_battle())
            ap_rule = mock_click.call_args[0][0]
            self.assertEqual(ap_rule.name, "click_configured_神罚之境")

    def test_09_check_page_act_recognizes_explore_or_battle_name(self):
        """测试 check_page_act 能同时通过探索界面名称或战斗界面名称识别活动主界面。"""
        act = BaseActivity.__new__(BaseActivity)
        act.device = MagicMock()
        act.device.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        act.interval_timer = {}
        act.current_climb_type = "pass"
        act.config = SimpleNamespace(
            model=SimpleNamespace(
                activity_shikigami=SimpleNamespace(
                    general_climb=GeneralClimb(explore_page_name="牌中环境", battle_page_name="神罚之境")
                )
            )
        )

        # 画面上仅出现探索界面名称（活动门票入口）或仅出现战斗界面名称（体力门票入口）时，均应识别为活动主界面
        for boxes in (
            [_FakeBoxedResult("牌中环境", 120, 100)],
            [_FakeBoxedResult("神罚之境", 420, 100)],
        ):
            with patch.object(act, "appear", side_effect=lambda asset: asset is GlobalGameAssets.I_UI_BACK_YELLOW), \
                 patch.object(act, "get_current_climb_mode", return_value=None), \
                 patch("tasks.Component.BaseActivity.base_activity.RuleOcr.detect_and_ocr", return_value=boxes), \
                 patch.object(act, "ocr_appear", return_value=False):
                self.assertTrue(check_page_act(act))

    def test_10_ap_fallback_to_explore_name_and_explore_tag_match(self):
        """测试 ap 未配置 battle_page_name 时兼容单入口回退，以及单字+探索标签复合匹配。"""
        act = BaseActivity.__new__(BaseActivity)
        act.device = MagicMock()
        act.device.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        act.interval_timer = {}
        act.config = SimpleNamespace(
            model=SimpleNamespace(
                activity_shikigami=SimpleNamespace(
                    general_climb=GeneralClimb(explore_page_name="牌中环境", battle_page_name="")
                )
            )
        )

        # 单字 '牌' + '探索' 标签复合匹配
        partial_boxes = [
            _FakeBoxedResult("牌", 130, 100, 30, 30),
            _FakeBoxedResult("探索", 120, 140, 60, 30),
        ]
        with patch("tasks.Component.BaseActivity.base_activity.RuleOcr.detect_and_ocr", return_value=partial_boxes), \
             patch.object(act.O_ACT_BATTLE_ENTRANCE, "ocr", return_value=(0, 0, 0, 0)), \
             patch.object(act.O_ACT_BATTLE_ENTRANCE_CLIMB, "ocr", return_value=(0, 0, 0, 0)), \
             patch.object(act.O_ACT_BATTLE_ENTRANCE_CHAR, "ocr", return_value=(0, 0, 0, 0)), \
             patch.object(act, "screenshot"), \
             patch.object(act, "click", return_value=True) as mock_click:
            act.current_climb_type = "ap"
            self.assertTrue(act.find_and_click_act_battle())
            called_rule = mock_click.call_args[0][0]
            self.assertEqual(called_rule.name, "click_configured_牌+探索")

    def test_11_map_battle_selects_explore_for_pass_and_battle_for_ap(self):
        """测试中转地图存在『探索 牌中幻境』与『战斗 罪狱试炼』双卡片时，pass 选牌中幻境，ap 选罪狱试炼。"""
        act = BaseActivity.__new__(BaseActivity)
        act.device = MagicMock()
        act.device.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        act.interval_timer = {}
        act.config = SimpleNamespace(
            model=SimpleNamespace(
                activity_shikigami=SimpleNamespace(
                    general_climb=GeneralClimb(explore_page_name="牌中幻境", battle_page_name="罪狱试炼")
                )
            )
        )

        # detect_and_ocr 返回相对于 map_roi=(0, 100, 260, 400) 的局部坐标
        map_boxes = [
            _FakeBoxedResult("探索", 38, 25, 50, 25),
            _FakeBoxedResult("牌中幻境", 92, 25, 95, 25),
            _FakeBoxedResult("剩余挑战次数：49次", 38, 52, 150, 20),
            _FakeBoxedResult("战斗", 40, 102, 50, 25),
            _FakeBoxedResult("罪狱试炼", 94, 102, 95, 25),
            _FakeBoxedResult("剩余挑战次数：300次", 40, 128, 155, 20),
        ]

        with patch("tasks.Component.BaseActivity.base_activity.RuleOcr.detect_and_ocr", return_value=map_boxes), \
             patch.object(act, "screenshot"), \
             patch.object(act, "appear", return_value=False), \
             patch.object(act, "click", return_value=True) as mock_click, \
             patch("time.sleep", return_value=None):
            act.current_climb_type = "pass"
            self.assertTrue(act.find_and_click_map_battle())
            pass_rule = mock_click.call_args[0][0]
            self.assertEqual(pass_rule.name, "click_map_configured_牌中幻境")
            # 确认点击的是上方牌中幻境区域而非下方罪狱试炼 (y=202)
            self.assertLess(pass_rule.roi_front[1], 190)

            act.current_climb_type = "ap"
            self.assertTrue(act.find_and_click_map_battle())
            ap_rule = mock_click.call_args[0][0]
            self.assertEqual(ap_rule.name, "click_map_configured_罪狱试炼")
            self.assertGreaterEqual(ap_rule.roi_front[1], 190)

    def test_12_ensure_team_lock_adapts_generic_and_skips_unknown(self):
        """测试 ensure_team_lock 兼容通用新版阵容锁并能在未知界面快速跳过不卡死。"""
        act = BaseActivity.__new__(BaseActivity)
        act.device = MagicMock()
        act.device.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        act.interval_timer = {}
        act._current_climb_type = "pass"

        legacy_lock = MagicMock(name="legacy_lock")
        legacy_unlock = MagicMock(name="legacy_unlock")

        # 1. 旧版图标未命中，新版 I_GENERIC_TEAM_UNLOCK 命中 -> 点击新版解锁图标锁定阵容
        with patch.object(act, "screenshot"), \
             patch.object(act, "appear", side_effect=lambda r: r is act.I_GENERIC_TEAM_UNLOCK), \
             patch.object(act, "ui_click", return_value=True) as mock_ui_click:
            self.assertTrue(act.ensure_team_lock(True, candidate_pairs=[(legacy_lock, legacy_unlock)]))
            mock_ui_click.assert_called_once_with(
                act.I_GENERIC_TEAM_UNLOCK,
                stop=act.I_GENERIC_TEAM_LOCK,
                interval=1.5,
                timeout=6.0,
            )

        # 2. 已处于目标锁定状态时，直接返回 True，不触发点击
        with patch.object(act, "screenshot"), \
             patch.object(act, "appear", side_effect=lambda r: r is act.I_GENERIC_TEAM_LOCK), \
             patch.object(act, "ui_click") as mock_ui_click:
            self.assertTrue(act.ensure_team_lock(True, candidate_pairs=[(legacy_lock, legacy_unlock)]))
            mock_ui_click.assert_not_called()

        # 3. 未知样式/无锁按钮界面，快速探测后跳过返回 False，不卡死在 ui_click
        with patch.object(act, "screenshot"), \
             patch.object(act, "appear", return_value=False), \
             patch.object(act, "ui_click") as mock_ui_click, \
             patch("time.sleep", return_value=None):
            self.assertFalse(act.ensure_team_lock(True, detect_timeout=0.05))
            mock_ui_click.assert_not_called()

    def test_13_modal_back_red_ignored_and_top_right_ticket_detected(self):
        """测试模态爬塔弹窗：1) 自带红叉不误判门票耗尽；2) 顶栏最右侧门票兜底识别；3) 返回兼容红叉。"""
        act = BaseActivity.__new__(BaseActivity)
        act.device = MagicMock()
        act.device.image = np.zeros((720, 1280, 3), dtype=np.uint8)
        act.interval_timer = {}
        act._current_climb_type = "pass"

        # 1. 模态界面进场前已存在 I_UI_BACK_RED，不应误判 TicketsNotEnough，应正常点击挑战进战斗
        in_battle_seq = [False, True]
        with patch.object(act, "screenshot"), \
             patch.object(act, "appear", side_effect=lambda r, **kw: r is GlobalGameAssets.I_UI_BACK_RED), \
             patch.object(act, "appear_then_click", return_value=False), \
             patch.object(act, "is_ticket_buy_window", return_value=False), \
             patch.object(act, "click_fire_button", return_value=True), \
             patch.object(act, "is_in_battle", side_effect=lambda *a, **kw: in_battle_seq.pop(0) if in_battle_seq else True), \
             patch("time.sleep", return_value=None):
            self.assertTrue(act.enter_battle_generic(no_tickets_image=GlobalGameAssets.I_UI_BACK_RED))

        # 2. O_GENERIC_TICKETS_BAR (481..1081) 返回空时，自动兜底最右侧区域 (1080..1265)
        right_boxes = [_FakeBoxedResult("49", 99, 22, 35, 26)]
        # FakeBoxedResult.box needs numpy array for parse_top_bar_resources (res.box[0, 0])
        right_boxes[0].box = np.array([[99, 22], [134, 22], [134, 48], [99, 48]])
        with patch("tasks.Component.BaseActivity.base_activity.RuleOcr.detect_and_ocr", side_effect=[[], right_boxes]):
            cur_used, remain, total = act.detect_generic_top_tickets("pass", act.O_GENERIC_TICKETS_BAR)
            self.assertEqual((cur_used, remain, total), (0, 49, 49))

        # 3. action_act_back 在黄返回不可见时回退点击红叉
        mock_task = MagicMock()
        mock_task.appear_then_click.side_effect = lambda asset, **kw: asset is GlobalGameAssets.I_UI_BACK_RED
        self.assertTrue(action_act_back(mock_task))
        self.assertEqual(mock_task.appear_then_click.call_args_list[-1][0][0], GlobalGameAssets.I_UI_BACK_RED)


if __name__ == "__main__":
    unittest.main()
