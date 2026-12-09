# This Python file uses the following encoding: utf-8
"""阴界之门任务配置模型。"""
from pydantic import BaseModel, Field, field_validator

from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.config_base import ConfigBase, dynamic_hide
from tasks.Component.config_scheduler import NoServerUpdateScheduler


class NetherworldConfig(BaseModel):
    netherworld_group_team: str = Field(default='-1,-1', description='switch_group_team_help')


class NetherworldBattleConfig(GeneralBattleConfig):
    netherworld_hide_fields = dynamic_hide('lock_team_enable')
    continuous_battle: bool = True

    @field_validator('continuous_battle', mode='after')
    @classmethod
    def validate_continuous_battle(cls, v):
        return True


class Netherworld(ConfigBase):
    scheduler: NoServerUpdateScheduler = Field(default_factory=NoServerUpdateScheduler)
    netherworld_config: NetherworldConfig = Field(default_factory=NetherworldConfig)
    netherworld_battle_config: NetherworldBattleConfig = Field(default_factory=NetherworldBattleConfig)
