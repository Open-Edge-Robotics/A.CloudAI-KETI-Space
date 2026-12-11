# KETI Space 백엔드 인터페이스 계약 v1

이 문서는 구현된 `/api/v1` HTTP와 WebSocket 백엔드의 계약입니다.
기존 `/shoecare`, `/winecellar` 연동 API도 유지합니다. 웹 화면의 실행 안내는 [FRONTEND.md](FRONTEND.md)에 있습니다.
기기에서 거부된 기능은 지원 목록에서 제외합니다.

관련 문서: [슈케어 API](CONTROL_API.md), [와인셀러 API](WINECELLAR_API.md).

## 화면과 연결

| 경로 | 용도 |
|---|---|
| `/dashboard` | 대시보드 |
| `/control` | 기기 제어 |
| `/concierge` | 컨시어지 요청 |
| `/robot` | 로봇(RoboClaw) 요청 |
| `/concierge-client` | 직원용 컨시어지 수신 |
| `/api/v1/ws` | 웹 화면이 연결하는 공통 WebSocket |
| `/api/v1/concierge/ws` | 컨시어지 직원용 요청 목록의 실시간 수신 |

프론트엔드 빌드 폴더를 BACKEND_FRONTEND_DIR로 지정하면 위 화면 경로에서
같은 index.html과 정적 자산을 제공합니다. 지정 전에는 화면 주소가 404이며 API만 제공합니다.
프론트엔드 빌드가 준비된 배포에서는 `/concierge-client`도 같은 빌드로 제공합니다.

브라우저는 같은 서버의 웹 주소에 접속하고 최초 접속 시 `/auth/login`에서 웹 접속 비밀번호를 입력합니다.
서버는 로그인 전 UI, 정적 자산, `/api/v1` HTTP, WebSocket 접근을 차단합니다.
로그인 쿠키는 365일간 유효하고 사용 시 갱신되며, HTTP와 WebSocket에 자동으로 전달됩니다.
WebSocket은 로그인 쿠키와 같은 Origin이 필요합니다. 로그인과 쿠키 기반 변경 요청도 같은 Origin만 허용합니다.
설정과 전체 로그인 해제는 [README](../README.md#웹-접속-비밀번호와-로그인-유지)를 참고하세요.
LG 계정, 토큰, 브라우저 프로필과 기존 연동 API 키는 백엔드에서만 관리합니다.
화면 구분은 UI 용도이며 보안 권한 구분이 아닙니다. 웹 로그인한 장치는 제어 요청을 보낼 수 있습니다.
기존 `/shoecare/`, `/winecellar/`는 별도 `X-API-Key` 인증을 유지하며 이 키로 UI나 `/api/v1`에 접근할 수는 없습니다.
미인증 API에는 401, UI에는 로그인 페이지로의 303 리다이렉트, WebSocket에는 연결 거부를 반환합니다.
`/health`의 단순 생존 응답은 인증 없이 사용할 수 있습니다.
컨시어지 수신 화면 `/concierge-client`와 로봇 프록시 `/api/v1/robot`도 같은 로그인을 사용합니다.

컨시어지 WebSocket은 연결 직후, 요청 생성과 확인 시
`{"type":"concierge.requests","data":[...]}`로 현재 미확인 목록을 전송합니다.
유휴 시에는 15초마다 `{"type":"heartbeat"}`를 보내며 클라이언트는 문자열 `ping`으로 응답합니다.
요청 생성과 확인은 기존 HTTP API로 처리하고 수신 연결에서는 기기 제어를 실행하지 않습니다.
재연결 시 최신 목록을 다시 받아 누락을 복구하며 로그인 쿠키와 같은 Origin 검증은 기존 WebSocket과 동일합니다.

컨시어지 요청은 HTTP API로 생성, 조회, 확인합니다. 모두 로그인 쿠키가 필요합니다.

| 메서드/경로 | 내용 |
|---|---|
| `GET /api/v1/concierge/requests` | 미확인 요청 목록. 각 항목은 id, room, kind(water/towel/help), created_at, acknowledged_at |
| `POST /api/v1/concierge/requests` | `{"id": UUID, "room": "107", "kind": "water"}`. 같은 ID와 같은 내용은 중복 생성하지 않고, 같은 ID와 다른 내용은 409 |
| `POST /api/v1/concierge/requests/{id}/acknowledge` | 요청 확인. 모든 수신 화면의 미확인 목록에서 제거 |

요청은 SQLite에 저장되어 서버 재시작 후에도 보존됩니다. `GET /api/v1/concierge/events`는
SSE 호환 경로로 남아 있지만 웹 클라이언트는 WebSocket을 사용합니다.

백엔드 하나가 LG 로그인, 작업 큐, 상태 캐시를 관리하고 모든 화면에 같은 상태를 전달합니다.
HTTP 조회는 기본적으로 캐시를 읽으며 화면마다 LG 조회를 추가하지 않습니다.
기기 ID는 논리 이름 `shoecare`, `winecellar`를 사용하고 실제 LG UUID는 서버에서 매핑합니다.

## HTTP 조회

기기와 명령 조회 응답은 `{"data": ..., "meta":{"server_id":"...","revision":1}}`로 통일합니다.
컨시어지와 로봇 API는 각 절에 적은 `{"data": ...}` 형식을 사용합니다.
날짜와 시각은 ISO 8601, 시각에는 UTC 오프셋을 포함합니다. 알 수 없는 값은 `null`입니다.

| 메서드/경로 | 내용 |
|---|---|
| `GET /health` | 서버 생존 확인. LG 연결 성공을 의미하지 않음 |
| `GET /api/v1/state` | 연결 상태, 두 기기의 상태와 처리 중 명령 |
| `GET /api/v1/devices` | 기기 이름, 모델, capabilities |
| `GET /api/v1/devices/{id}/status` | 정규화한 상태 |
| `GET /api/v1/devices/{id}/settings` | 정규화한 설정 |
| `GET /api/v1/devices/{id}/firmware` | 조회 전용 펌웨어 정보. LG가 보장하지 않는 필드는 null |
| `GET /api/v1/devices/shoecare/history` | 사용 이력. `count=10`(1~100), `since`는 오프셋 있는 시각 |
| `GET /api/v1/devices/{id}/energy` | `start_date`, `end_date`, `period=hour/day/month` |
| `GET /api/v1/devices/winecellar/door-history` | 같은 날짜와 집계 파라미터로 문 열림 횟수와 시간 |
| `GET /api/v1/devices/winecellar/light-schedules` | 조명 모드, 기본 밝기, 예약 목록 |
| `GET /api/v1/devices/winecellar/wines` | 와인 목록 |
| `GET /api/v1/connection` | LG 공유 연결 상태, 마지막 오류, 대기 작업 수 |
| `GET /api/v1/commands/{request_id}` | 명령의 최근 진행 상태와 결과 |
| `POST /api/v1/commands` | WebSocket과 동일한 명령 봉투를 받는 HTTP 대체 경로. 202와 현재 명령 상태 반환 |
| `GET /api/v1/diagnostics/devices` | 계정에서 검색한 기기 목록. 설정된 두 기기만 제어 가능 |
| `GET /api/v1/diagnostics/devices/{id}/snapshot` | 상태 원본만 제공. 계정, SSID 등 기기 등록 메타데이터 제외 |
| `GET /api/v1/diagnostics/devices/{id}/model` | 모델 정보와 지원 값. 서명 URL과 인증 정보 제외 |

에너지와 문 이력의 기본 날짜는 Asia/Seoul 기준 이번 달 1일~오늘, period는 month입니다.
시작일이 종료일보다 늦으면 422입니다. 사용 이력의 기본 since는 90일 전입니다.
실제 데이터가 없으면 빈 목록이며, LG 조회 실패를 빈 데이터로 바꾸지 않습니다.
집계 응답은 날짜, 값, 단위가 확인된 항목만 정규화합니다. 단위를 추측하지 않습니다.
에너지는 items의 date/consumption/unit(Wh), 문 이력은 date/compartment/open_count/open_seconds,
사용 이력은 timestamp/operation/upper/lower 등을 제공합니다. 펌웨어는 update_available,
update_status_raw, upgrade_mode, parts, modem입니다. 실제 버전이 없는 부품은 version=null입니다.
이 조회들의 source에는 민감 정보를 제거한 원본을 보존합니다.

## 공통 기기 상태

| 필드 | 형식과 의미 |
|---|---|
| `id`, `name`, `model` | 기기 식별과 표시 정보 |
| `online` | LG가 보고한 온라인 여부. 조회 실패와 구분, 불명은 null |
| `observed_at` | 마지막 성공 조회 시각 |
| `source_updated_at` | LG 스냅샷 자체의 시각. 없으면 null |
| `stale` | 성공 조회 후 30초 초과 또는 조회 실패 시 true |
| `last_error` | 최근 조회 실패의 code/message, 정상 조회 후 null |
| `revision` | 해당 상태가 변경된 서버 이벤트의 revision |
| `state`, `settings` | 아래 기기별 객체 |
| `pending_commands` | 해당 기기의 queued/executing 명령 ID |

capabilities에는 허용 action, 파라미터 enum, 범위, 단위, 읽기 전용 여부,
`verified`/`model_defined` 검증 수준과 상태별 조건을 담습니다. 검증하지 않은 지원을
실검증된 것으로 표시하지 않습니다. LG 내부 모델의 모든 enum을 자동 노출하지 않습니다.

초기 폴링 기본안은 유휴 기기 5초, 슈케어 운전 중 2초입니다. 하나의 LG 작업 큐에서
조회 중복을 합치고 명령을 우선 처리합니다. 화면 개수로 조회 빈도가 늘지 않습니다.
명령 직후에는 관련 상태/리소스를 추가 조회해 반영을 확인합니다.
LG가 오래된 스냅샷을 반환할 수 있으므로 observed_at과 source_updated_at을 구분합니다.
상태 HTTP는 캐시만 읽습니다. 목록과 이력은 5초, 모델/펌웨어/검색 목록은 60초 동안
동일 조회를 공유하고, 명령 확인은 캐시를 우회해 재조회합니다. 조회 범위별 캐시는 최대 64개입니다.

## 슈케어 상태와 설정

| `state` 필드 | 내용 |
|---|---|
| `power` | on/off/unknown |
| `operation` | idle/running/paused/unknown. 원본은 `operation_raw`에 보존 |
| `door` | open/closed/unknown |
| `dual_care` | boolean 또는 null |
| `upper`, `lower` | course, phase_raw, remaining_minutes, initial_minutes, dry_minutes, stopped |
| `reservation` | enabled, reported_minutes. 요청값이나 완료 시각과 같다고 가정하지 않음 |
| `keeping` | enabled, remaining_minutes |
| `error` | raw_code, message. 알려진 NONE이면 null, 모르는 코드는 보존 |
| `display_locked` | childLock 읽기 전용, 불명은 null |

`phase_raw`에는 PRESTEAM, STEAM 등 실제 진행 코드를 보존합니다. UI 표시용 이름은
백엔드가 알고 있는 코드에만 제공합니다. 알려지지 않은 상태를 idle로 바꾸지 않습니다.
에너지 모니터링, 필터, 원격 상태 등 단위나 의미가 확정되지 않은 부가 원본 값은 진단
스냅샷에서 조회할 수 있으며, 단위를 붙인 공개 지표로 추측해 변환하지 않습니다.

| `settings` 필드 | 허용 값 | LG 매핑 |
|---|---|---|
| `sound_level` | off/low/mid/high/very_high | LEVEL_OFF/LOW/MID/HIGH/VERYHIGH |
| `end_melody` | 0, 1 | END_MELODY_0/1 |
| `initial_screen` | 0, 1, 2, 3 | INIT_LCD_0/1/2/3 |
| `auto_order_courses` | boolean | autoOrderCourse ON/OFF |
| `panel_courses` | 중복 없는 코스 배열 | panelCrsList. 쓰기는 전용 명령 |

코스 ID와 LG 매핑:

| 웹 ID | LG 값 |
|---|---|
| none | NONE |
| standard | STYLING_STANDARD |
| leather | STYLING_LEATHER |
| suede | STYLING_SUEDE |
| golf | STYLING_GOLF |
| sanitary | SANITARY_POWER |
| sanitary_leather | SANITARY_LEATHER |
| dry | DRY_STANDARD |
| timed_dry | DRY_TIME |
| speed | STYLING_SPEED |
| soccer | STYLING_SOCCER |

## 와인셀러 상태와 설정

| `state` 필드 | 내용 |
|---|---|
| `target_temperature_c` | 설정 온도. 실측 온도가 아님. 변환 불명 시 null |
| `room_condition` | raw_code와 알려진 표시명. GOOD 등을 보존 |
| `door` | open/closed/unknown |
| `light` | brightness_percent, mode(off/always_on/scheduled/unknown) |
| `display_locked` | 조회 전용 |

원본 온도 단위도 진단에서 확인할 수 있습니다. 현재 모델은 단일 구역입니다.

| `settings` 필드 | 허용 값 |
|---|---|
| `touch_sound_enabled` | boolean |
| `door_alarm_sound` | default/melody_1/melody_2/melody_3/melody_4 |
| `door_alarm_delay_seconds` | 60,90,120,150,180,210,240,270,300,360,420,480,540,600 |
| `notifications_enabled` | boolean. 알림 그룹 10501만 수정, 다른 그룹 보존 |

예약 목록 형식은 `mode`, `default_brightness_percent`, `timezone="Asia/Seoul"`,
`items`입니다. 각 항목은 id, start_time, end_time, brightness_percent입니다.
시간은 HH:mm, 밝기는 10~100 정수이며 10% 단위, 최대 5개입니다. LG의 예약은 매일 반복되는
시각 설정이며 별도 요일 선택을 제공하지 않습니다. 개별 비활성화는 지원하지 않습니다.

와인 목록은 id, name, kind, position, saved_date, count, rating, notes, empty, opened와
조회 가능한 메타데이터와 수동 등록, 수량/평점/메모 수정, 삭제를 제공합니다.
position은 all, shelf_1~4로 모델 선반에 매핑합니다.
백엔드는 기존 레코드의 다른 필드를 유지하며 수정 필드를 병합합니다. 특정 메타데이터가
LG에 저장된다고 확인되지 않았다면 편집 가능 필드로 보장하지 않습니다.

## 명령 목록

모든 명령은 WebSocket command.execute로 받습니다. 알 수 없는 필드나 action, 다른
기기의 명령은 거부합니다. boolean에 문자열이나 숫자를 대신 받지 않습니다.

| 대상 | action | params |
|---|---|---|
| 슈케어 | power.set | on: boolean |
| 슈케어 | course.set | compartment: upper/lower, course: 위 ID, dry_minutes?: 30/40/50/60/90/120/150 |
| 슈케어 | dual_care.set | enabled: boolean |
| 슈케어 | operation.start | {} |
| 슈케어 | operation.pause | {} |
| 슈케어 | operation.resume | {} |
| 슈케어 | operation.stop | compartment: upper/lower/all |
| 슈케어 | reservation.set | minutes: 양의 정수. 아래 검증 조건 참고 |
| 슈케어 | reservation.cancel | {} |
| 슈케어 | keeping.set | enabled: boolean |
| 슈케어 | settings.update | patch: 위 settings 중 panel_courses 제외, 최소 한 필드 |
| 슈케어 | panel_courses.set | courses: none 제외 10종 중 1~10개, 중복 없음 |
| 와인셀러 | temperature.set | celsius: 5~18 정수 |
| 와인셀러 | light.set | brightness_percent: 0~100 정수, 10% 단위 |
| 와인셀러 | light_mode.set | mode: off/always_on/scheduled, default_brightness_percent?: 10~100, 10% 단위 |
| 와인셀러 | light_schedule.save | id?: 수정 시 기존 ID, start_time, end_time, brightness_percent |
| 와인셀러 | light_schedule.delete | schedule_id: 기존 ID |
| 와인셀러 | settings.update | patch: 위 와인셀러 settings의 최소 한 필드 |
| 와인셀러 | wine.save | id?: 수정 시 기존 ID, 신규 필수 name/kind/position/saved_date/count, rating?/notes?/empty?/opened? |
| 와인셀러 | wine.delete | wine_id: 기존 ID |
| 공유 | state.refresh | device_ids?: 두 논리 ID 배열, 생략 시 둘 다 |
| 공유 | connection.reconnect | {} |
| 공유 | devices.discover | {}. 검색만 수행, 대상 기기 설정은 변경하지 않음 |
| 기기별 | model.refresh | {}. 슈케어 서명 URL 갱신; 와인셀러 로컬 정의 한계는 아래 참고 |

wine.save 신규 기본값은 rating=0, notes="", empty=false, opened=false입니다.
수동 등록의 미지정 생산 국가에는 LG 웹의 기본 선택값 Etc를 사용합니다.
count는 양의 정수, rating은
0~5 정수, name은 1~200자, saved_date는 YYYY-MM-DD입니다. kind/position은
capabilities의 enum을 따릅니다. 수정은 id와 변경 필드만 받으며 name 등 미제공 필드는 유지합니다.
kind는 red/white/rose/sparkling/dessert이며 LG의 Red/White/Rose/Sparkling/Dessert에
매핑합니다. 이 값들은 웹 정의의 선택값입니다.
모델에 표기된 49병 용량은 안내 정보로 제공하며, 실제 적재량이나 와인 이력의 개수를
판단하는 값으로 사용하지 않습니다.
향후 enum/범위는 모델 근거와 실제 저장 검증을 구분해 capabilities로 제공합니다.

와인셀러 model.refresh는 실제 정의 파일을 인증 헤더 없이 내려받아 내장 추출본과 비교합니다.
대시보드 modelJsonVer=0.4와 파일 Info.version=1.04는 서로 다른 값이므로 직접 비교하지 않습니다.
모델 변경을 발견하면 MODEL_CHANGED로 알립니다.
기존 정의를 유지하며 새 정의를 자동 적용하지 않습니다. state.refresh와 connection.reconnect 역시 완료 후 실제 조회로 확인합니다.

## 상태별 조건과 부작용

- 전원이 필요한 슈케어 명령에 임의의 자동 전원 켜기를 추가하지 않습니다. POWER_REQUIRED를 반환합니다.
- 하단 코스 설정은 dual_care=true일 때만 받습니다. 모드 전환으로 코스가 바뀔 수 있어
  변경 후 양쪽 코스를 다시 조회합니다. dry_minutes는 timed_dry 코스에만 지정합니다.
- operation.stop은 실행 중이면 일시정지 확인 후 해당 칸 정지 플래그를 보냅니다.
  all은 활성 칸을 각각 정지합니다. 다른 칸의 계속 운전 여부도 조회합니다.
- panel_courses.set은 auto_order_courses=false로 변경하고 확인한 뒤 저장합니다.
  이 부작용은 명령 결과와 상태에 표시합니다. 이전 ON으로 자동 복귀하지 않습니다.
- reservation.set은 대기 상태에서만 받습니다. 실제 검증 입력은 120분이며, 최소, 최대, 간격과
  정확한 완료 시각은 아직 확정되지 않았습니다. v1 capabilities에는 verified_values=[120]을
  명시하고, 추가 값은 검증 전에는 OUT_OF_VERIFIED_RANGE로 거부합니다.
  requested_minutes와 reported_minutes를 분리하고 완료 시각을 계산하지 않습니다.
- reservation.cancel은 대기 상태에서 0을 설정합니다. 운전/일시정지 상태에서 예약 취소를
  위해 정지가 필요하면 STOP_REQUIRED를 반환하고 몰래 정지하지 않습니다.
- light.set은 모드를 off 또는 always_on으로 바꾸지만 저장된 예약은 유지합니다.
  light_mode.set, 예약 저장과 삭제는 모드가 어떻게 바뀌는지 결과와 상태에 표시합니다.
  LG의 예약 저장은 CUSTOM, 삭제는 CUSTOM 요청을 사용하므로 기존 모드를 보장하지 않습니다.
- 사용자가 요청한 문 상태 무시 정책을 유지합니다. 슈케어 door=open만으로 실행을 차단하지 않습니다.
  실제 LG 거부나 기기 오류는 그대로 처리합니다.

## WebSocket 메시지와 명령 수명

클라이언트 연결 직후 별도 구독 없이 두 기기의 state.snapshot을 받습니다.
두 디스플레이는 현재 선택한 화면을 공유합니다. 대시보드 보기 자체는 기기 명령을 보내지 않으며,
한쪽에서 조작 화면으로 이동하면 다른 쪽도 같은 화면으로 이동합니다.

```json
{
  "type": "command.execute",
  "request_id": "5ca68c72-7185-49ed-bbe8-7dc4f76acb16",
  "payload": {
    "device_id": "winecellar",
    "action": "temperature.set",
    "params": {"celsius": 12}
  }
}
```

공유 명령은 device_id=null입니다. 서버 이벤트는 다음 봉투를 공통으로 사용합니다.

```json
{
  "type": "command.result",
  "server_id": "서버_시작마다_새_UUID",
  "event_id": "고유_UUID",
  "revision": 42,
  "sent_at": "2026-10-30T01:00:00+09:00",
  "request_id": "5ca68c72-7185-49ed-bbe8-7dc4f76acb16",
  "payload": {
    "device_id": "winecellar",
    "status": "confirmed",
    "applied": {"target_temperature_c": 12},
    "effects": [],
    "error": null
  }
}
```

| 이벤트 | payload |
|---|---|
| state.snapshot | connection, devices, pending_commands, recent_commands, resource_versions, ui_state |
| ui.state | values, ui_revision, client_id, mutation_id. UI 상태 전체와 보낸 패치 식별자 |
| device.state | device_id와 해당 기기의 전체 상태와 설정 객체. 부분 패치가 아님 |
| command.result | 명령 ID, 상태, 확인된 변경, 부작용, 오류 |
| connection.state | 공유 LG 연결 상태와 마지막 확인과 오류 |
| resource.changed | device_id, resource: wines/light_schedules/history/energy/firmware/model/devices, version |
| heartbeat | 서버 시각. 클라이언트는 heartbeat.ack로 응답 |

명령 상태는 queued → executing → confirmed/failed/uncertain입니다.
confirmed는 상태와 리소스 재조회에서 결과를 확인한 경우입니다. LG의 HTTP 200이나
상위 resultCode=0000만으로 confirmed가 되지 않습니다. 모델 같은 정적 조회 작업은
해당 요청의 완료를 확인합니다. 잘못된 명령은 queued 전에 failed로 돌려줍니다.

여러 LG 요청이 필요한 명령은 원자적이지 않습니다. 일부만 적용되면 failed의
`error.code=PARTIAL_APPLY`, 적용한 steps와 최신 상태를 함께 반환합니다.
네트워크 유실로 마지막 요청 결과가 불명확하면 uncertain으로 끝내고 자동 재전송하지 않습니다.
후속 관찰로 상태가 달라질 수 있지만, uncertain 명령의 원인과 실행 여부를 추측해 덮어쓰지 않습니다.

request_id는 UUID이며 명령 저널에 저장합니다. 같은 ID와 같은 요청의 재수신은 기존 결과만
반환하고, 반환하고, 같은 ID와 다른 요청은 REQUEST_ID_CONFLICT입니다. 저널 기록 후 실행합니다.
서버 재시작 시 실행 중이던 명령은 uncertain 처리하며 재실행하지 않습니다.
서버 시작 시 7일 지난 완료 저널을 정리하며, 정리된 ID는 더 이상 중복 방지를 보장하지 않습니다.
브라우저는 터치 때마다 새 ID를 만들고 연결 재시도에는 기존 ID를 사용합니다.
부분 실행된 uncertain 명령에 새 ID를 자동 발급해 재시도하지 않습니다.

기본 작업 제한은 기존처럼 180초입니다. 아직 대기 중인 만료 작업은 취소하고 failed,
이미 실행 중인 작업은 진행을 추적합니다. WebSocket이 끊겨도 명령을 취소하거나 다시 실행하지 않습니다.
명령의 개별 반영 확인 제한을 넘으면 uncertain으로 표시합니다. 사용자 설정을 임의로 원복하지 않습니다.

revision은 서버 내 전역 증가 번호입니다. 같은 이벤트는 모든 화면에 같은 번호로 보냅니다.
서버 ID가 바뀌거나 연결이 복구되면 클라이언트는 전체 snapshot으로 상태를 교체합니다.
오프라인 동안의 이벤트 재생은 v1에서 제공하지 않습니다. 리소스 버전도 snapshot으로 받아
연결 복구 후 예약, 와인 목록을 재조회할 수 있습니다.
heartbeat는 15초마다 보내고 45초 동안 응답이 없으면 연결을 정리합니다.
재연결은 1/2/4/8/최대 15초에 소량의 무작위 지연을 더합니다.
느린 화면은 상태 이벤트를 최신값으로 합치며 명령 결과는 저널에서 다시 조회할 수 있습니다.

## 로봇 프록시

서버는 `.env`의 `ROBOTS_JSON`에 등록된 RoboClaw 로봇의 HTTP 채널을 대신 호출합니다.
브라우저에는 로봇 `id`와 `name`만 노출하고 `url`과 토큰은 전달하지 않습니다.

| 메서드/경로 | 내용 |
|---|---|
| `GET /api/v1/robot/robots` | 등록된 로봇 목록 `{id, name}` |
| `GET /api/v1/robot/robots/{id}/health` | 생존 확인. 연결 실패도 200과 `{online:false, reason}`으로 응답 |
| `GET /api/v1/robot/robots/{id}/status` | 로봇 상태 원본 |
| `POST /api/v1/robot/robots/{id}/task` | `{"instruction": "...", "context": "..."}`. 동기 응답 |
| `GET /api/v1/robot/images/{image_id}` | 저장된 결과 이미지(PNG/JPEG) |

`instruction`은 1~2000자, `context`는 선택이며 최대 4000자입니다. `health`는 5초,
`status`는 20초, `task`는 190초까지 기다립니다. `task` 응답의 스킬 결과에 `image_base64`가
있으면 서버가 `data/robot_images/`에 저장하고 응답에는 `images` 이미지 ID 배열만 남깁니다.
이미지 ID는 32자리 16진수와 `.png`/`.jpg`로 제한하며 브라우저 캐시는 `private, max-age=86400`입니다.

오류: `ROBOT_NOT_FOUND`(404), `ROBOT_UNREACHABLE`(502), `ROBOT_REJECTED`(502),
`ROBOT_RATE_LIMITED`(429), `ROBOT_ERROR`(502), `ROBOT_IMAGE_NOT_FOUND`(404).
로봇이 401/403을 반환하면 `ROBOT_REJECTED`로 사유를 전달합니다.

## 오류와 제외 항목

오류는 code, message, retryable, details를 사용합니다. 주요 code는 INVALID_ARGUMENT,
UNSUPPORTED_ACTION, OUT_OF_VERIFIED_RANGE, POWER_REQUIRED, DUAL_CARE_REQUIRED,
STOP_REQUIRED, INVALID_STATE, BUSY, LG_REJECTED, DEVICE_ERROR, LOGIN_REQUIRED,
UPSTREAM_UNAVAILABLE, COMMAND_UNCERTAIN, PARTIAL_APPLY, REQUEST_ID_CONFLICT,
MODEL_CHANGED입니다. retryable=true가 물리 명령의 자동 재전송을 허가하는 것은 아닙니다.
HTTP 검증은 422, 없는 리소스는 404, LG 실패는 502, 로그인/연결 대기는 503입니다.
WebSocket 오류는 command.result 또는 연결 프로토콜 error 이벤트로 전달합니다.

TUBCLEAN, autoKeepMode, 슈케어 시계와 날짜 설정, 직접 reservation=OFF 명령,
반영되지 않는 구형 와인셀러 조명 경로와 신규 예약 useYn=N은 지원하지 않습니다.
와인셀러 전원과 패널 잠금 쓰기, 슈케어 잠금 쓰기처럼 확인되지 않은 제어도 추가하지 않습니다.
펌웨어 설치, 기기 삭제, 계정 변경, 와인 라벨 외부 인식은 범위 밖입니다.

LG 원시 control/capability는 서버 내부 어댑터에 유지하고 새 웹 인터페이스에서 임의 명령으로
노출하지 않습니다. 대신 위 명령이 기존의 검증된 경로로 변환됩니다.
검사 실행 방법은 [TESTING.md](TESTING.md)를 참고하세요.


## 화면 미러링 프로토콜

기기 제어와 별도로 UI 상태를 공유합니다. 클라이언트는 다음 메시지를 보냅니다.

```json
{
  "type": "ui.patch",
  "client_id": "5ca68c72-7185-49ed-bbe8-7dc4f76acb16",
  "mutation_id": "ce2c3702-72df-42dd-8b31-6697a22ac5d5",
  "changes": {
    "shell.path": "/control?device=winecellar",
    "control.device": "winecellar",
    "control.winecellar.selected": "temperature",
    "wine.temperature.value": 12,
    "wine.temperature.dirty": true
  },
  "remove_prefixes": []
}
```

서버는 현재 UI 값에 changes를 적용하고 ui.state를 모든 연결에 방송합니다.
remove_prefixes는 등록 창을 새로 열 때 해당 폼의 이전 값과 요청 ID를 지우는 용도입니다.
client_id와 mutation_id는 UUID이며, 키는 shell/control/shoe/wine/settings/records/pages/toast/robot
네임스페이스만 허용합니다. 값은 JSON이며 키 300개, 256KB로 제한합니다.
화면 경로는 /control, /dashboard, /concierge, /robot, 기기는 shoecare/winecellar만 허용합니다.

UI 패치는 물리 명령 큐에 넣지 않습니다. 원격 화면은 state를 반영할 뿐 클릭/submit을
재실행하지 않으며, 실제 명령은 조작한 클라이언트의 command.execute 한 건만 처리합니다.
송신자는 자신의 미확인 UI 편집을 이전 방송으로 덮어쓰지 않도록 mutation_id로 확인하고
아직 확인되지 않은 로컬 편집을 다시 겹쳐 표시합니다. 재접속 때는 서버 UI 상태로 합류하며
미전송 UI 편집이나 물리 명령을 자동 재전송하지 않습니다.

ui_state는 {values, ui_revision}이며 /api/v1/state와 연결/느린 구독자 state.snapshot에도 포함됩니다.
값은 기존 SQLite의 screen_state 테이블에 저장해 서버 재시작 후 복구합니다.
recent_commands에는 최근 결과와 공유 확인 창이 참조하는 요청 결과를 포함합니다.
참조한 결과가 사라졌으면 uncertain으로 표시해 새 화면에서 저장을 다시 실행하지 않도록 합니다.
초기 공통 화면은 /control입니다. 새 브라우저에서 연 URL보다 서버의 공유 화면이 우선합니다.

버블 UI는 control.bubbles.active(null/shoecare/winecellar)와
control.bubbles.panelOpen(boolean)을 함께 패치합니다. 기본값은 선택 없음, 하위 버블 접힘이며,
기능 선택/하위 버블 접힘도 UI 변경이므로 물리 명령 큐를 사용하지 않습니다.
