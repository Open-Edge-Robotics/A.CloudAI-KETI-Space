"""Validated public actions; LG protocol constants stay behind the adapter."""
from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

COURSES = dict(zip(
    ['none', 'standard', 'leather', 'suede', 'golf', 'sanitary', 'sanitary_leather', 'dry', 'timed_dry', 'speed', 'soccer'],
    ['NONE', 'STYLING_STANDARD', 'STYLING_LEATHER', 'STYLING_SUEDE', 'STYLING_GOLF', 'SANITARY_POWER', 'SANITARY_LEATHER', 'DRY_STANDARD', 'DRY_TIME', 'STYLING_SPEED', 'STYLING_SOCCER']))
Course = Literal['none', 'standard', 'leather', 'suede', 'golf', 'sanitary', 'sanitary_leather', 'dry', 'timed_dry', 'speed', 'soccer']
SOUND = dict(zip(['off', 'low', 'mid', 'high', 'very_high'], ['LEVEL_OFF', 'LEVEL_LOW', 'LEVEL_MID', 'LEVEL_HIGH', 'LEVEL_VERYHIGH']))
MELODY = dict(zip(['default', 'melody_1', 'melody_2', 'melody_3', 'melody_4'], ['DEFAULT', 'SOUND1', 'SOUND2', 'SOUND3', 'SOUND4']))
MODES = {'off': 'OFF', 'always_on': 'ALWAYS_ON', 'scheduled': 'CUSTOM'}
KINDS = dict(zip(['red', 'white', 'rose', 'sparkling', 'dessert'], ['Red', 'White', 'Rose', 'Sparkling', 'Dessert']))
POSITIONS = {'all': '@WN_ROOM_WINE_ONLY_W', **{f'shelf_{i}': f'@WN_ROOM_WINE_ONLY_{i}_W' for i in range(1, 5)}}
DRY_MINUTES = [30, 40, 50, 60, 90, 120, 150]
ALARM_SECONDS = [60, 90, 120, 150, 180, 210, 240, 270, 300, 360, 420, 480, 540, 600]


class DomainError(Exception):
    def __init__(self, code, message, status=422, details=None):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status
        self.details = details or {}

    def public(self):
        return {'code': self.code, 'message': self.message,
                'retryable': self.code in ('BUSY', 'LOGIN_REQUIRED', 'UPSTREAM_UNAVAILABLE'), 'details': self.details}


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)


class Empty(Strict):
    pass


class On(Strict):
    on: bool


class Enabled(Strict):
    enabled: bool


class CourseParams(Strict):
    compartment: Literal['upper', 'lower']
    course: Course
    dry_minutes: int | None = None

    @model_validator(mode='after')
    def dry_valid(self):
        if self.dry_minutes is not None and (self.course != 'timed_dry' or self.dry_minutes not in DRY_MINUTES):
            raise ValueError('dry_minutes requires timed_dry and a supported duration')
        return self


class Stop(Strict):
    compartment: Literal['upper', 'lower', 'all']


class Reservation(Strict):
    minutes: int = Field(gt=0)


class ShoePatch(Strict):
    sound_level: Literal['off', 'low', 'mid', 'high', 'very_high'] | None = None
    end_melody: int | None = Field(default=None, ge=0, le=1)
    initial_screen: int | None = Field(default=None, ge=0, le=3)
    auto_order_courses: bool | None = None

    @model_validator(mode='after')
    def nonempty(self):
        if not self.model_fields_set or any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError('patch must contain non-null fields')
        # Literal[int] otherwise accepts booleans in Pydantic.
        for k in ('end_melody', 'initial_screen'):
            if isinstance(getattr(self, k), bool):
                raise ValueError('integer required')
        return self


class ShoeSettings(Strict):
    patch: ShoePatch


class PanelCourses(Strict):
    courses: list[Course] = Field(min_length=1, max_length=10)

    @field_validator('courses')
    @classmethod
    def unique(cls, value):
        if 'none' in value or len(value) != len(set(value)):
            raise ValueError('panel courses must be unique and cannot include none')
        return value


class Temperature(Strict):
    celsius: int = Field(ge=5, le=18)


class Light(Strict):
    brightness_percent: int = Field(ge=0, le=100, multiple_of=10)


class LightMode(Strict):
    mode: Literal['off', 'always_on', 'scheduled']
    default_brightness_percent: int | None = Field(default=None, ge=10, le=100, multiple_of=10)


class Schedule(Strict):
    id: str | None = Field(default=None, min_length=1, max_length=100)
    start_time: str = Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    end_time: str = Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    brightness_percent: int = Field(ge=10, le=100, multiple_of=10)

    @model_validator(mode='after')
    def distinct_times(self):
        if self.start_time == self.end_time:
            raise ValueError('start and end must differ')
        return self


class DeleteSchedule(Strict):
    schedule_id: str = Field(min_length=1, max_length=100)


class WinePatch(Strict):
    touch_sound_enabled: bool | None = None
    door_alarm_sound: Literal['default', 'melody_1', 'melody_2', 'melody_3', 'melody_4'] | None = None
    door_alarm_delay_seconds: int | None = None
    notifications_enabled: bool | None = None

    @model_validator(mode='after')
    def nonempty(self):
        if not self.model_fields_set or any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError('patch must contain non-null fields')
        if self.door_alarm_delay_seconds is not None and self.door_alarm_delay_seconds not in ALARM_SECONDS:
            raise ValueError('unsupported alarm duration')
        return self


class WineSettings(Strict):
    patch: WinePatch


class Wine(Strict):
    id: str | None = Field(default=None, min_length=1, max_length=100)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    kind: Literal['red', 'white', 'rose', 'sparkling', 'dessert'] | None = None
    position: Literal['all', 'shelf_1', 'shelf_2', 'shelf_3', 'shelf_4'] | None = None
    saved_date: str | None = None
    count: int | None = Field(default=None, gt=0)
    rating: int | None = Field(default=None, ge=0, le=5)
    notes: str | None = Field(default=None, max_length=10000)
    empty: bool | None = None
    opened: bool | None = None

    @field_validator('saved_date')
    @classmethod
    def valid_date(cls, value):
        if value is not None and date.fromisoformat(value).isoformat() != value:
            raise ValueError('YYYY-MM-DD required')
        return value

    @model_validator(mode='after')
    def required_fields(self):
        if any(getattr(self, k) is None for k in self.model_fields_set):
            raise ValueError('explicit null is not supported')
        if self.id is None and any(getattr(self, k) is None for k in ('name', 'kind', 'position', 'saved_date', 'count')):
            raise ValueError('new wine requires name, kind, position, saved_date, count')
        if self.id is not None and self.model_fields_set <= {'id'}:
            raise ValueError('update requires changed fields')
        return self


class DeleteWine(Strict):
    wine_id: str = Field(min_length=1, max_length=100)


class Refresh(Strict):
    device_ids: list[Literal['shoecare', 'winecellar']] | None = Field(default=None, min_length=1, max_length=2)

    @field_validator('device_ids')
    @classmethod
    def unique(cls, value):
        if value is not None and len(value) != len(set(value)):
            raise ValueError('duplicate devices')
        return value


class Payload(Strict):
    device_id: Literal['shoecare', 'winecellar'] | None
    action: str = Field(min_length=1, max_length=80)
    params: dict


class Command(Strict):
    type: Literal['command.execute'] = 'command.execute'
    request_id: str
    payload: Payload

    @field_validator('request_id')
    @classmethod
    def uuid(cls, value):
        return str(UUID(value))


SHOE_ACTIONS = {'power.set': On, 'course.set': CourseParams, 'dual_care.set': Enabled,
    'operation.start': Empty, 'operation.pause': Empty, 'operation.resume': Empty, 'operation.stop': Stop,
    'reservation.set': Reservation, 'reservation.cancel': Empty, 'keeping.set': Enabled,
    'settings.update': ShoeSettings, 'panel_courses.set': PanelCourses, 'model.refresh': Empty}
WINE_ACTIONS = {'temperature.set': Temperature, 'light.set': Light, 'light_mode.set': LightMode,
    'light_schedule.save': Schedule, 'light_schedule.delete': DeleteSchedule, 'settings.update': WineSettings,
    'wine.save': Wine, 'wine.delete': DeleteWine, 'model.refresh': Empty}
SHARED_ACTIONS = {'state.refresh': Refresh, 'connection.reconnect': Empty, 'devices.discover': Empty}


def parse_command(data):
    try:
        command = Command.model_validate(data)
        p = command.payload
        actions = {None: SHARED_ACTIONS, 'shoecare': SHOE_ACTIONS, 'winecellar': WINE_ACTIONS}[p.device_id]
        if p.action not in actions:
            raise DomainError('UNSUPPORTED_ACTION', '이 기기에서 지원하지 않는 명령입니다.')
        values = actions[p.action].model_validate(p.params).model_dump(exclude_unset=True)
        if p.action == 'reservation.set' and values['minutes'] != 120:
            raise DomainError('OUT_OF_VERIFIED_RANGE', '현재 검증된 예약 입력은 120분입니다.')
        p.params = values
        return command
    except ValidationError as exc:
        raise DomainError('INVALID_ARGUMENT', '명령 형식이나 허용 값을 확인하세요.', details={
            'fields': [list(e['loc']) for e in exc.errors(include_input=False, include_context=False)]}) from None


def capabilities(device):
    actions = SHOE_ACTIONS if device == 'shoecare' else WINE_ACTIONS
    result = {name: {'params': cls.model_json_schema(), 'verification': 'verified'} for name, cls in actions.items()}
    for name in ('model.refresh',):
        result[name]['verification'] = 'adapter'
    if device == 'shoecare':
        result['reservation.set']['verified_values'] = [120]
        result['reservation.set']['params']['properties']['minutes']['enum'] = [120]
        result['course.set']['dry_minutes'] = DRY_MINUTES
        result['course.set']['conditions'] = {'lower': 'dual_care', 'dry_minutes': 'timed_dry'}
        result['panel_courses.set']['effects'] = ['auto_order_courses=false']
    else:
        result['wine.save']['model_defined_values'] = {'kind': list(KINDS), 'position': list(POSITIONS)}
        result['wine.save']['verified_values'] = {'kind': ['red'], 'position': ['all']}
        result['wine.save']['create_required'] = ['name', 'kind', 'position', 'saved_date', 'count']
        result['light.set']['effects'] = ['mode changes; saved schedules retained']
    return {'actions': result, 'read_only': ['firmware', 'display_locked'], 'units': {
        'temperature': 'celsius', 'brightness': 'percent', 'duration': 'minutes'},
        'shared_actions': {name: cls.model_json_schema() for name, cls in SHARED_ACTIONS.items()}}
