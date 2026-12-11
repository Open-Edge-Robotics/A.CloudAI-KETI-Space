# 슈케어 제어 API 사용법

모든 요청에 `X-API-Key`를 넣습니다. 웹 앱에서는 상태 조건과 명령 수명을 관리하는 `/api/v1`을 사용합니다.
상위 응답이 성공이어도 적용은 비동기일 수 있으므로 `/shoecare/status/raw`의
`result.snapshot.shoeStyler`를 확인합니다.

## 기본 제어

| 기능 | 메서드/경로 | JSON |
|---|---|---|
| 전원 켜기 | POST `/shoecare/power` | `{"on":true}` |
| 전원 끄기 | POST `/shoecare/power` | `{"on":false}` |
| 현재 코스 시작 | POST `/shoecare/start` | 본문 없음 |
| 일시정지 | POST `/shoecare/control` | `{"cmd":"command","value":"PAUSE"}` |
| 재개 | POST `/shoecare/control` | `{"cmd":"command","value":"RESUME"}` |
| 상단 정지 | POST `/shoecare/control` | 일시정지 후 `{"cmd":"flagStopTop","value":"ON"}` |
| 하단 정지 | POST `/shoecare/control` | 일시정지 후 `{"cmd":"flagStopBottom","value":"ON"}` |

정지 플래그는 일시정지 상태를 확인한 뒤 보냅니다. 듀얼 운전에서 특정 칸만 중단하면 다른 칸의 상태도 함께 확인하세요.

단일 코스의 상태 전환:

```mermaid
stateDiagram-v2
    INITIAL --> RUNNING: START
    RUNNING --> PAUSE: PAUSE
    PAUSE --> RUNNING: RESUME
    PAUSE --> INITIAL: flagStopTop 또는 flagStopBottom = ON
    INITIAL --> POWEROFF: 전원 끄기
    RUNNING --> POWEROFF: 전원 끄기
```

## 코스와 건조 시간

`POST /shoecare/control`에 다음 `cmd`와 `value`를 사용합니다.

| cmd | value |
|---|---|
| `dualCare` | `ON`, `OFF` |
| `courseTop`, `courseBottom` | 아래 코스 값 |
| `timeDryTop`, `timeDryBottom` | `TIMEDRY_30`, `TIMEDRY_40`, `TIMEDRY_50`, `TIMEDRY_60`, `TIMEDRY_90`, `TIMEDRY_120`, `TIMEDRY_150` |

코스 값:

`NONE`, `STYLING_STANDARD`, `STYLING_LEATHER`, `STYLING_SUEDE`, `STYLING_GOLF`,
`SANITARY_POWER`, `SANITARY_LEATHER`, `DRY_STANDARD`, `DRY_TIME`,
`STYLING_SPEED`, `STYLING_SOCCER`.

하단 코스는 `dualCare=ON`에서 설정합니다.
듀얼케어 모드 전환 시 기본 코스가 다시 선택되는 것을 관측했으므로,
**모드 전환 후 원하는 상단과 하단 코스를 다시 설정**하세요.
`TUBCLEAN`은 모델 정의에는 있지만 현재 기기의 직접 제어에서 ACK 11로 거부됐습니다.
웹 앱에 노출하는 명령과 제약은 [BACKEND_INTERFACE.md](BACKEND_INTERFACE.md)를 참고하세요.

## 예약

대기 상태(`INITIAL`)에서 `POST /shoecare/control`로 설정하고 취소합니다.

| 동작 | JSON |
|---|---|
| 시간 설정 | `{"cmd":"reserveTime","value":"120"}` |
| 시간 해제 | `{"cmd":"reserveTime","value":"0"}` |

입력한 예약 시간과 기기가 보고하는 시간은 다를 수 있습니다. 웹 앱의 `/api/v1`은 120분 예약만 허용하며 운전 중 예약 취소는 먼저 운전을 종료해야 합니다. 별도 `reservation=OFF` 쓰기는 제공하지 않습니다.

## 기타 설정

모두 `POST /shoecare/control` 형식입니다.

| cmd | value |
|---|---|
| `keepingMode` | `ON`, `OFF` — 보관 옵션 설정 |
| `autoOrderCourse` | `ON`, `OFF` |
| `buzzerLevel` | `LEVEL_OFF`, `LEVEL_LOW`, `LEVEL_MID`, `LEVEL_HIGH`, `LEVEL_VERYHIGH` |
| `endMelody` | `END_MELODY_0`, `END_MELODY_1` |
| `initLCD` | `INIT_LCD_0`, `INIT_LCD_1`, `INIT_LCD_2`, `INIT_LCD_3` |

소리와 테마 설정은 기기 보고값을 기준으로 표시합니다. 보관 옵션 설정과 코스 종료 후 보관 운전은 구분합니다.
`autoKeepMode`, 시계/날짜 표시 등 기기가 거부한 설정은 웹 앱 명령으로 제공하지 않습니다.

## 패널 코스 목록

`PUT /shoecare/courses`에 원하는 전체 코스 목록을 순서대로 보냅니다.
코스 값은 중복 없이 지정하며 먼저 `autoOrderCourse=OFF`로 설정합니다.

```json
{
  "courses": [
    "STYLING_STANDARD", "SANITARY_POWER", "STYLING_SPEED", "SANITARY_LEATHER",
    "STYLING_LEATHER", "DRY_STANDARD", "DRY_TIME", "STYLING_SUEDE",
    "STYLING_GOLF", "STYLING_SOCCER"
  ]
}
```

## 웹 capability 제어

`POST /shoecare/capability`는 웹의 변환 제어 경로를 제공합니다.
전원 API도 내부적으로 같은 경로를 사용합니다.

```json
{
  "capability_id": "onOff",
  "command": "setOnOff",
  "arguments": {"onOff": "on"}
}
```

이는 기기가 거부하는 명령을 강제로 적용하는 API가 아닙니다.
기기 거부 응답은 `DEVICE_COMMAND_REJECTED` 또는 `LG_COMMAND_REJECTED`로 반환합니다.
`door`는 조회와 기록용이며 별도의 실행 차단 조건으로 사용하지 않습니다.
서버나 검증 스크립트는 기기 펌웨어와 하드웨어를 수정하지 않습니다.
