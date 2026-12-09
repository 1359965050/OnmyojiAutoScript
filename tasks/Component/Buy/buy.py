# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import time

from tasks.GameUi.page import random_click
from typing import Union

from module.atom.image import RuleImage
from module.atom.ocr import RuleOcr
from module.atom.click import RuleClick
from module.logger import logger
from module.base.timer import Timer

from tasks.base_task import BaseTask
from tasks.Component.Buy.assets import BuyAssets

class Buy(BaseTask, BuyAssets):

    def buy_one(self, start_click: Union[RuleImage, RuleOcr, RuleClick],
                check_image: RuleImage):
        """
        购买一个物品
        :param check_image: 购买确认时候的图片
        :param start_click: 开始点击
        :return:
        """
        wait_timer = Timer(15).start()
        while 1:
            if wait_timer.reached():
                logger.warning('Buy_one wait check_image timeout')
                return False
            self.screenshot()

            if self.appear(check_image):
                break

            if isinstance(start_click, RuleImage):
                if self.appear_then_click(start_click, interval=1):
                    continue
            elif isinstance(start_click, RuleOcr):
                if self.ocr_appear_click(start_click, interval=1):
                    continue
            elif isinstance(start_click, RuleClick):
                if self.click(start_click, interval=1):
                    continue
        confirm_timer = Timer(20).start()
        while 1:
            if confirm_timer.reached():
                logger.warning('Buy_one confirm timeout')
                return False
            self.screenshot()

            if self.appear(self.I_BUY_RMB):
                # 用人民币购买的，就取消
                logger.warning('OAS do not support buy with RMB')
                cancel_timer = Timer(10).start()
                while 1:
                    if cancel_timer.reached():
                        logger.warning('Buy_one cancel RMB dialog timeout')
                        break
                    self.screenshot()
                    if not self.appear(self.I_BUY_RMB):
                        break
                    if self.click(self.C_BUY_CANCEL, interval=1):
                        continue
                return False

            if self.appear(self.I_BUY_SUCCESS):
                self.ui_click_until_smt_disappear(random_click(), self.I_BUY_SUCCESS, interval=0.8)
                logger.info('Get reward success')
                break

            if self.ui_reward_appear_click():
                reward_timer = Timer(15).start()
                while 1:
                    if reward_timer.reached():
                        logger.warning('Buy_one reward wait timeout')
                        break
                    self.screenshot()
                    # 等待动画结束
                    if not self.ui_reward_appear(threshold=0.6):
                        logger.info('Get reward success')
                        break
                    # 一直点击
                    if self.ui_reward_appear_click():
                        continue
                break

            if self.click(self.C_BUY_ONE, interval=2.8):
                continue

        return True

    def _set_buy_number(
        self,
        number: int | None,
        *,
        add_interval: float = 0.8,
        ocr_interval: float | None = 0.8,
        warn_msg: str = 'Buy_more set quantity timeout',
        log_zero: bool = True,
    ) -> None:
        """设置批量购买弹窗的数量：None 表示拉满，否则点击加号直至达到目标数量或 OCR 连续 4 次稳定。"""
        if number is None:
            self.appear_then_click(self.I_BUY_PLUS, interval=0.4)
            time.sleep(0.5)
            self.appear_then_click(self.I_BUY_PLUS, interval=0.4)
            return

        number_record = []
        ocr_timer = Timer(ocr_interval).start() if ocr_interval else None
        add_timer = Timer(30).start()
        while True:
            if add_timer.reached():
                logger.warning(warn_msg)
                break
            self.screenshot()

            if self.appear_then_click(self.I_BUY_ADD, interval=add_interval):
                continue

            if ocr_timer is not None:
                if not ocr_timer.reached():
                    continue
                ocr_timer.reset()
            current = self.O_BUY_NUMBER.ocr(self.device.image)
            if current >= number:
                break
            if log_zero and current == 0:
                logger.warning(f'OCR current number failed {current}')
            number_record.append(current)
            if len(number_record) >= 4:
                if number_record[0] == number_record[1] == number_record[2] == number_record[3]:
                    break
                number_record.pop(0)

    def buy_more(self, start_click: Union[RuleImage, RuleOcr, RuleClick],
                 number: int = None):
        """
        购买多个物品
        :param start_click:
        :param number: 不指定就是拉满
        :return:
        """
        enter_timer = Timer(15).start()
        try_click_count = 0
        while 1:
            if enter_timer.reached():
                logger.warning('Buy_more enter dialog timeout')
                return False
            self.screenshot()

            if self.appear(self.I_BUY_PLUS):
                break
            if try_click_count >= 5:
                logger.warning(f'Buy_more failed, try_click_count: {try_click_count}')
                logger.warning('Close the purchase')
                return False

            if isinstance(start_click, RuleImage):
                if self.appear_then_click(start_click, interval=1):
                    try_click_count += 1
                    continue
            elif isinstance(start_click, RuleOcr):
                if self.ocr_appear_click(start_click, interval=1):
                    try_click_count += 1
                    continue
            elif isinstance(start_click, RuleClick):
                if self.click(start_click, interval=1):
                    try_click_count += 1
                    continue
        # 设置购买的数量
        self._set_buy_number(number, add_interval=0.8, ocr_interval=0.8, warn_msg='Buy_more set quantity timeout', log_zero=True)

        buy_more_mx_click = 5
        confirm_timer = Timer(20).start()

        # 购买确认
        while 1:
            if confirm_timer.reached():
                logger.warning('Buy_more confirm timeout')
                return False
            self.screenshot()

            if self.ui_reward_appear_click():
                time.sleep(0.5)
                reward_timer = Timer(15).start()
                while 1:
                    if reward_timer.reached():
                        logger.warning('Buy_more reward wait timeout')
                        break
                    self.screenshot()
                    # 等待动画结束
                    if not self.ui_reward_appear(threshold=0.6):
                        logger.info('Get reward success')
                        break
                    # 一直点击
                    if self.ui_reward_appear_click():
                        continue
                break

            if buy_more_mx_click <= 0:
                logger.warning('Buy more click times limit')
                return False

            # 如果这个购买已达上限
            if self.appear(self.I_UI_CONFIRM_SAMLL):
                self.ui_click_until_disappear(self.I_UI_CONFIRM_SAMLL, interval=1)
                logger.warning('Buy number limit')
                return False

            if self.click(self.C_BUY_MORE, interval=2):
                buy_more_mx_click -= 1
                continue

    def buy_check_money(self, target: RuleOcr, minimum: int):
        """
        检查钱是否足够
        :param target:
        :param minimum:
        :return:
        """
        self.screenshot()
        if not isinstance(target, RuleOcr):
            logger.error('Target is not RuleOcr')
            return False
        current = target.ocr(self.device.image)
        if not isinstance(current, int):
            logger.warning('OCR current money failed')
            return False
        if current >= minimum:
            logger.info('Money is enough')
            return True
        logger.info('Money is not enough')
        return False



if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    t = Buy(c, d)

