"""HTTP routes; every LG operation is submitted to the shared owner thread."""
from datetime import date, datetime, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import Body, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator


class TemperatureBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    celsius: StrictInt = Field(ge=5, le=18)


class BrightnessBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brightness: StrictInt

    @field_validator("brightness")
    @classmethod
    def supported_brightness(cls, value):
        if value not in range(0, 101, 10):
            raise ValueError("밝기는 0~100%, 10% 단위여야 합니다.")
        return value


class WineControlBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    values: dict[str, str | StrictInt] = Field(min_length=1, max_length=7)


class NotificationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


class LightItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scheduleId: str | None = Field(default=None, min_length=1, max_length=100)
    startTime: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    endTime: str = Field(pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    brightness: StrictInt = Field(ge=10, le=100, multiple_of=10)
    # LG forces a newly created item to Y even if N was submitted.
    useYn: Literal["Y"] = "Y"


class LightScheduleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["OFF", "ALWAYS_ON", "CUSTOM"]
    brightness: Literal["10", "20", "30", "40", "50", "60", "70", "80", "90", "100"]
    item: list[LightItem] = Field(default_factory=list, max_length=5)


class DeleteLightBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: list[dict[str, str]] = Field(min_length=1, max_length=5)


def install_winecellar_routes(app, execute, auth):
    def route(method, path, **kwargs):
        return app.api_route("/winecellar" + path, methods=[method], dependencies=auth,
                             tags=["WineCellar"], **kwargs)

    @route("GET", "/status")
    async def wine_status():
        return {"status": await execute("wine_read", "status"),
                "fetched_at": datetime.now(timezone.utc).isoformat()}

    @route("GET", "/status/raw")
    async def wine_raw():
        return await execute("wine_read", "status_raw")

    @route("GET", "/model")
    async def wine_model():
        return await execute("wine_read", "model")

    @route("PUT", "/temperature")
    async def wine_temperature(body: TemperatureBody):
        return await execute("wine_write", "temperature", body.celsius)

    @route("PUT", "/light")
    async def wine_light(body: BrightnessBody):
        return await execute("wine_write", "control", {"lightStatusV2": body.brightness})

    @route("POST", "/control")
    async def wine_control(body: WineControlBody):
        return await execute("wine_write", "control", body.values)

    async def dated(action, start_date, end_date, period):
        today = datetime.now(ZoneInfo("Asia/Seoul")).date()
        start, end = start_date or today.replace(day=1), end_date or today
        if start > end:
            raise HTTPException(422, detail={"code": "INVALID_DATE_RANGE", "message": "시작일은 종료일보다 늦을 수 없습니다."})
        return await execute("wine_read", action, {"period": period, "startDate": start.isoformat(), "endDate": end.isoformat()})

    @route("GET", "/energy")
    async def wine_energy(start_date: date | None = None, end_date: date | None = None,
                          period: Literal["hour", "day", "month"] = "month"):
        return await dated("energy", start_date, end_date, period)

    @route("GET", "/door-history")
    async def wine_door_history(start_date: date | None = None, end_date: date | None = None,
                                period: Literal["hour", "day", "month"] = "month"):
        return await dated("door_history", start_date, end_date, period)

    @route("GET", "/firmware")
    async def wine_firmware():
        return await execute("wine_read", "firmware")

    @route("GET", "/light-schedule")
    async def wine_light_schedule():
        return await execute("wine_read", "light_schedule")

    @route("PUT", "/light-schedule")
    async def wine_set_light_schedule(body: LightScheduleBody):
        return await execute("wine_write", "set_light_schedule", body.model_dump(exclude_none=True))

    @route("POST", "/light-schedule/delete")
    async def wine_delete_light_schedule(body: DeleteLightBody):
        return await execute("wine_write", "delete_light_schedule", body.item)

    @route("GET", "/wines")
    async def wine_list():
        return await execute("wine_read", "wines")

    @route("POST", "/wines", description="LG 웹의 와인 저장·수정 요청 본문. 수동 등록과 수량·평점·메모 수정·삭제 실검증. WINECELLAR_API.md 참조.")
    async def wine_save(body: dict = Body(...)):
        return await execute("wine_write", "save_wines", body)

    @route("POST", "/wines/delete")
    async def wine_delete(body: dict = Body(...)):
        return await execute("wine_write", "delete_wines", body)

    @route("GET", "/notifications")
    async def wine_notifications():
        return await execute("wine_read", "notifications")

    @route("PUT", "/notifications")
    async def wine_set_notifications(body: NotificationBody):
        return await execute("wine_write", "set_notifications", body.enabled)
