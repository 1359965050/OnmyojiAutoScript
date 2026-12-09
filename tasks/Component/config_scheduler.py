# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
from datetime import time
from pydantic import Field, field_validator

from tasks.Component.config_base import ConfigBase, TimeDelta, DateTime, Time, dynamic_hide

class Scheduler(ConfigBase):
    enable: bool = Field(default=False, description='enable_help')
    next_run: DateTime = Field(default=DateTime.fromisoformat("2023-01-01 00:00:00"), description='next_run_help')
    priority: int = Field(default=5, description='priority_help')

    success_interval: TimeDelta = Field(default=TimeDelta(days=1), description='success_interval_help')
    failure_interval: TimeDelta = Field(default=TimeDelta(days=1), description='failure_interval_help')
    server_update: Time = Field(default=Time(hour=9, minute=0, second=0), description='server_update_help')
    delay_date: int = Field(default=1, description='delay_date_help', ge=1, le=31)
    float_time: Time = Field(default=Time(hour=0, minute=0, second=0), description='float_time_help')


class NoServerUpdateScheduler(Scheduler):
    """隐藏并禁用强制服务执行时间的调度器（由任务自带固定时间窗口接管）。"""

    no_server_update_hide_fields = dynamic_hide('server_update')

    @field_validator('server_update', mode='after')
    @classmethod
    def validate_server_update(cls, v):
        return time(hour=9, minute=0, second=0)


if __name__ == "__main__":
    dict_s = {
        "enable": False,
        "next_run": "2026-07-19T14:15:37",
        "priority": 5,
        "success_interval": "10 00:00:01",
        "failure_interval": "10 00:00:01",
        "server_update": "09:03:00",
        "float_time": "02:00:05"
    }
    s = Scheduler(**dict_s)
    print(s.model_dump())



