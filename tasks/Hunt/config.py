# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from pydantic import BaseModel, Field
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig

from tasks.Component.config_scheduler import NoServerUpdateScheduler
from tasks.Component.config_base import ConfigBase, dynamic_hide


class HuntConfig(BaseModel):
    kirin_group_team: str = Field(default='-1,-1', description='switch_group_team_help')


class HuntGeneralBattleConfig(GeneralBattleConfig):
    hunt_hide_fields = dynamic_hide('lock_team_enable')


class Hunt(ConfigBase):
    scheduler: NoServerUpdateScheduler = Field(default_factory=NoServerUpdateScheduler)
    hunt_config: HuntConfig = Field(default_factory=HuntConfig)
    kirin_battle_config: HuntGeneralBattleConfig = Field(default_factory=HuntGeneralBattleConfig)
