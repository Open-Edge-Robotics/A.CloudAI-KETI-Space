"""Normalization and redaction, independent of browser and transport."""
from datetime import datetime, timezone

from .schema import COURSES, KINDS, MELODY, MODES, POSITIONS, SOUND
from backend.devices.winecellar import MONITORING


def now():
    return datetime.now(timezone.utc).isoformat()


def flag(value):
    return {'ON': True, 'OFF': False, 'LOCK': True, 'UNLOCK': False}.get(value)


def door(value):
    return {'OPEN': 'open', 'CLOSE': 'closed'}.get(value, 'unknown')


def reverse(mapping, value):
    return next((k for k, v in mapping.items() if v == value), None)


def number(value):
    try:
        if isinstance(value, bool) or value is None:
            return None
        result = float(value)
        return int(result) if result.is_integer() else result
    except (TypeError, ValueError):
        return None


def suffix(value):
    try:
        return int(value.rsplit('_', 1)[1])
    except (AttributeError, ValueError, IndexError):
        return None


def normalize(device, raw, notification=None):
    result = raw.get('result')
    if not isinstance(result, dict) or not isinstance(result.get('snapshot'), dict):
        raise ValueError('LG snapshot missing')
    snap = result['snapshot']
    timestamp = number(snap.get('timestamp'))
    try:
        source_time = datetime.fromtimestamp(timestamp / 1000, timezone.utc).isoformat() if timestamp else None
    except (ValueError, OverflowError, OSError):
        source_time = None
    common = {'id': device, 'name': '슈케어' if device == 'shoecare' else '와인셀러',
        'model': result.get('modelName'), 'online': snap.get('online', result.get('online')),
        'source_updated_at': source_time, 'observed_at': now(), 'stale': False, 'last_error': None}
    if device == 'shoecare':
        s = snap.get('shoeStyler', {})
        raw_state = s.get('currentState')
        common['state'] = {'power': 'off' if raw_state == 'POWEROFF' else ('on' if raw_state in ('INITIAL', 'RUNNING', 'PAUSE') else 'unknown'),
            'operation': {'POWEROFF': 'idle', 'INITIAL': 'idle', 'RUNNING': 'running', 'PAUSE': 'paused'}.get(raw_state, 'unknown'),
            'operation_raw': raw_state, 'door': door(s.get('door')), 'dual_care': flag(s.get('dualCare')),
            'reservation': {'enabled': flag(s.get('reservation')), 'reported_minutes': number(s.get('reserveTime'))},
            'keeping': {'enabled': flag(s.get('keepingMode')), 'remaining_minutes': number(s.get('keepingRemainTime'))},
            'error': None if s.get('error') in (None, 'NONE') else {'raw_code': s['error'], 'message': '기기 오류'},
            'display_locked': flag(s.get('childLock'))}
        for public, key in [('upper', 'Top'), ('lower', 'Bottom')]:
            common['state'][public] = {'course': reverse(COURSES, s.get('course' + key)),
                'course_raw': s.get('course' + key), 'phase_raw': s.get('process' + key),
                'remaining_minutes': number(s.get('remainTime' + key)), 'initial_minutes': number(s.get('initialTime' + key)),
                'dry_minutes': suffix(s.get('timeDry' + key)), 'stopped': flag(s.get('flagStop' + key))}
        panel = s.get('panelCrsList')
        common['settings'] = {'sound_level': reverse(SOUND, s.get('buzzerLevel')),
            'end_melody': suffix(s.get('endMelody')), 'initial_screen': suffix(s.get('initLCD')),
            'auto_order_courses': flag(s.get('autoOrderCourse')),
            'panel_courses': [reverse(COURSES, v.get('courseValue')) for v in panel] if isinstance(panel, list) else None}
    else:
        s = snap.get('wnState', {})
        index = number(s.get('room1Temp'))
        unit = s.get('tempUnit')
        mapping = MONITORING.get('room1Temp_C' if unit == 'CELSIUS' else 'room1Temp_F', {}).get('valueMapping', {})
        temperature = number(mapping.get(str(index), {}).get('label')) if unit in ('CELSIUS', 'FAHRENHEIT') else None
        if temperature is not None and unit == 'FAHRENHEIT':
            temperature = round((temperature - 32) * 5 / 9, 2)
        common['state'] = {'target_temperature_c': temperature,
            'room_condition': {'raw_code': s.get('room1Status'), 'label': {'GOOD': '정상'}.get(s.get('room1Status'))},
            'door': door(s.get('atLeastOneDoorOpen')), 'display_locked': flag(s.get('displayLock')),
            'light': {'brightness_percent': number(s.get('lightStatusV2')), 'mode': reverse(MODES, s.get('lightSchedule')) or 'unknown'}}
        common['settings'] = {'touch_sound_enabled': flag(s.get('buzzerSoundOnOff')),
            'door_alarm_sound': reverse(MELODY, s.get('doorAlarmSound')),
            'door_alarm_delay_seconds': number(s.get('doorOpenAlarmTime')), 'notifications_enabled': notification}
    return common


def schedules(raw):
    return {'mode': reverse(MODES, raw.get('mode')) or 'unknown',
        'default_brightness_percent': number(raw.get('brightness')), 'timezone': 'Asia/Seoul',
        'items': [{'id': v.get('scheduleId'), 'start_time': v.get('startTime'), 'end_time': v.get('endTime'),
                   'brightness_percent': number(v.get('brightness')), 'active': v.get('useYn') == 'Y'} for v in raw.get('item', [])]}


def wines(raw):
    return [{'id': v.get('wineId'), 'name': v.get('wineName'), 'kind': reverse(KINDS, v.get('wineStyles')),
        'position': reverse(POSITIONS, v.get('position')), 'saved_date': v.get('saveDate'), 'count': number(v.get('wineCount')),
        'rating': number(v.get('myRating')), 'notes': v.get('tastingNote'), 'empty': {'Y': True, 'N': False}.get(v.get('isEmpty')),
        'opened': {'Y': True, 'N': False}.get(v.get('isOpen')),
        'metadata': {k: v.get(k) for k in ('producerCountry', 'producerName', 'vintage', 'grapeName', 'regionName', 'imageUrl')}}
        for v in raw.get('item', [])]


SENSITIVE = {'authorization', 'token', 'access_token', 'refresh_token', 'password', 'softappass',
             'ssid', 'userno', 'homeid', 'macaddress', 'deviceid', 'modeljsonuri', 'modeljsonurl', 'appmoduleuri'}


def redact(value):
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items() if k.lower() not in SENSITIVE
                and not k.lower().endswith(('uri', 'url'))}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str) and ('hdnts=' in value or 'X-Amz-' in value or value.startswith('Bearer ')):
        return None
    return value


def resource_view(device, resource, data):
    """Public read models; source keeps unrecognized vendor fields available."""
    if resource == 'firmware':
        modem = data.get('modemInfo') or {}
        return {'update_available': {'0': False, '1': True, '3': True, '5': True}.get(str(data.get('update'))),
            'update_status_raw': data.get('update'), 'upgrade_mode': data.get('upgradeMode'),
            'parts': [{'part_number': v.get('partNumber'), 'checksum': v.get('checksum'),
                       'version': v.get('version'), 'order': number(v.get('verOrder'))} for v in data.get('fwInfoList', [])],
            'modem': {'version': modem.get('appVersion'), 'type': modem.get('modemType')}, 'source': redact(data)}
    if resource == 'energy':
        # Both official SS and WN capability converters label power as Wh.
        return {'items': [{'date': v.get('usedDate'), 'consumption': number(v.get('power')), 'unit': 'Wh'}
                          for v in data.get('item', [])], 'source': redact(data)}
    if resource == 'door_history':
        return {'items': [{'date': v.get('usedDate'), 'compartment': 'wine_room',
                           'open_count': number(v.get('openCount')), 'open_seconds': number(v.get('openTime'))}
                          for v in data.get('item', []) if v.get('doorType') == 'UPPER_DOOR'], 'source': redact(data)}
    if resource == 'history':
        entries = []
        for row in data.get('item', []):
            shoe = {k.removeprefix('shoeStyler.'): v for k, v in row.items() if k.startswith('shoeStyler.')}
            normalized = normalize('shoecare', {'result': {'snapshot': {'shoeStyler': shoe, 'timestamp': row.get('timestamp')}}})
            state = normalized['state']
            entries.append({'timestamp': normalized['source_updated_at'], 'operation': state['operation'],
                'operation_raw': state['operation_raw'], 'upper': state['upper'], 'lower': state['lower'],
                'dual_care': state['dual_care'], 'error': state['error'], 'energy_wh': number(row.get('energyData'))})
        return {'items': entries, 'source': redact(data)}
    return redact(data)
