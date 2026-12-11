# 와인셀러 API

기존 FastAPI 서버에 `/winecellar` 경로를 추가했습니다. 실행 명령, LG 계정,
로그인 프로필, `X-API-Key`, 세션 복구와 단일 작업 큐는 슈케어와 같습니다.
추가 Python 패키지는 없습니다. `.env`의 `WINECELLAR_DEVICE_ID`로 대상을 지정합니다.

```bash
.venv/bin/python scripts/run_server.py
```

API 문서: http://127.0.0.1:8000/docs 의 **WineCellar** 항목.
다른 서버로 옮길 때는 `backend/devices/winecellar.py`, `backend/winecellar_routes.py`,
`resources/models/winecellar.json`도 함께 복사해야 합니다.

## 모델과 제어 기준

대상 모델은 `2REW2KRNV3__2`, 기기 종류는 105입니다. 모델 정의는 [resources/models/winecellar.json](../resources/models/winecellar.json)이며 어댑터가 시작할 때 읽습니다. 모델의 온도와 설정값, 웹 모듈의 제어 형식을 사용합니다.

응답 성공 뒤에는 상태나 목록을 다시 조회해 반영을 확인하세요. 웹 앱에 노출하는 명령과 상태 조건은 [BACKEND_INTERFACE.md](BACKEND_INTERFACE.md)에 있습니다.

## 요청 목록

`/health`를 제외한 기존 API와 동일하게 모든 요청에 `X-API-Key`가 필요합니다.

| 메서드 | 경로 | 용도/본문 |
|---|---|---|
| GET | `/winecellar/status` | 설정 온도 인덱스를 온도 값으로 변환한 요약 상태 |
| GET | `/winecellar/status/raw` | LG 원본, `result.snapshot.wnState` |
| GET | `/winecellar/model` | 추출 당시 모델 정의와 지원 값 |
| PUT | `/winecellar/temperature` | `{"celsius":12}` |
| PUT | `/winecellar/light` | `{"brightness":30}` |
| POST | `/winecellar/control` | `{"values":{"buzzerSoundOnOff":"OFF"}}` |
| GET | `/winecellar/energy` | 전력 이력 |
| GET | `/winecellar/door-history` | 문 열림 횟수와 시간 이력 |
| GET | `/winecellar/firmware` | 펌웨어 정보 조회 |
| GET | `/winecellar/light-schedule` | 조명 예약 조회 |
| PUT | `/winecellar/light-schedule` | 조명 모드와 예약 저장 |
| POST | `/winecellar/light-schedule/delete` | `{"item":[{"scheduleId":"조회한_ID"}]}` |
| GET | `/winecellar/wines` | 등록된 와인 목록 |
| POST | `/winecellar/wines` | 웹의 와인 저장/수정 본문 |
| POST | `/winecellar/wines/delete` | `{"item":[{"wineId":"조회한_ID"}]}` |
| GET | `/winecellar/notifications` | 제품 알림 설정 |
| PUT | `/winecellar/notifications` | `{"enabled":true}`, 알림 그룹 10501 |

연결 상태와 재연결은 공유 API `/shoecare/connection`,
`/shoecare/connection/reconnect`를 사용합니다. READY는 공유 연결의 마지막 작업 결과이며,
와인셀러가 현재 응답하는지는 `/winecellar/status`로 확인합니다.

에너지와 문 이력은 `start_date`, `end_date`(YYYY-MM-DD), `period`(hour/day/month)를
받습니다. 기본 범위는 한국 날짜 기준 이번 달 1일~오늘, 단위는 month입니다.
집계 항목과 실제 데이터 유무는 LG 응답을 따릅니다.

## 온도와 원시 제어

이 기기는 단일 구역이며 섭씨 설정 범위는 **5~18°C, 1°C 단위**입니다.
`room1Temp`는 측정 온도가 아니라 **목표 온도 인덱스**입니다.
`1 → 18°C`, `7 → 12°C`, `14 → 5°C`이며 `/temperature`가 변환합니다.
현재 기기 단위가 화씨이면 섭씨 전용 요청은 422로 거부합니다.
기기가 화씨로 설정돼 있다면 모델의 `_F` 매핑과 원시 요청을 사용하세요.
`tempUnit`은 현재 기기의 단위와 같아야 하며, 단위를 바꾸는 명령으로 사용하지 않습니다.

`POST /winecellar/control`의 `values` 허용 항목:

| 키 | 값 |
|---|---|
| `room1Temp` | 1~14 정수 인덱스. `tempUnit`과 함께 지정 |
| `tempUnit` | 현재 기기의 `CELSIUS` 또는 `FAHRENHEIT`. `room1Temp`과 함께 지정 |
| `lightStatusV2` | 0~100, 10% 단위. 이 항목은 다른 키와 분리해 요청 |
| `buzzerSoundOnOff` | `ON`, `OFF` |
| `doorAlarmSound` | `DEFAULT`, `SOUND1`, `SOUND2`, `SOUND3`, `SOUND4` |
| `doorOpenAlarmTime` | 60, 90, 120, 150, 180, 210, 240, 270, 300, 360, 420, 480, 540, 600초 |

조명 외에는 슈케어의 `vtCtrl`과 다른 `basicCtrl / dataSetList.wnState`를 사용합니다.
조명은 활성화된 업그레이드 `105-400`에 맞춰 `time-setting-mode`로 보냅니다.
0은 `OFF`, 나머지는 `ALWAYS_ON`과 해당 밝기로 설정하며, 저장된 예약 항목은 유지합니다.
따라서 직접 밝기를 지정하면 기존 조명 예약의 모드도 바뀝니다.
모델에 남아 있는 기존 35/70% 목록과 `basicCtrl` 조명 요청은 이 기기에서 반영되지 않았습니다.
기기 모델을 확인한 다음 제어합니다. 슈케어의 대상 ID는 변경하지 않습니다.
공유 모델에만 있고 이 기기 상태에서 `IGNORE`인 구역과 모드는 제어에 추가하지 않았습니다.
`displayLock`은 상태 조회 항목이며 쓰기 API를 추측해 만들지 않았습니다.
전원 끄기 capability도 확인되지 않아 전원 API는 없습니다.

## 조명 예약

모드만 저장하는 예:

```json
{"mode":"ALWAYS_ON","brightness":"30","item":[]}
```

예약을 추가하는 예:

```json
{
  "mode":"CUSTOM",
  "brightness":"30",
  "item":[
    {"startTime":"09:00","endTime":"18:00","brightness":30,"useYn":"Y"}
  ]
}
```

모드는 `OFF`, `ALWAYS_ON`, `CUSTOM`입니다. 웹 예약 UI의 밝기는 10~100%,
10% 단위이며 기본 밝기는 문자열, 개별 예약 밝기는 정수입니다.
수정할 때는 조회한 `scheduleId`를
개별 항목에 추가합니다. 한 요청의 예약 항목은 최대 5개입니다.
예약의 중복 시간, 기존 예약 합산 개수와 실제 적용 결과는 LG 서버가 검증합니다.
생성 시 `useYn=N`을 보내도 LG가 `Y`로 저장하므로 API는 `Y`만 받습니다.
예약을 사용하지 않으려면 모드를 `OFF`로 바꾸거나 해당 항목을 삭제하세요.

## 와인 목록과 알림

와인 저장은 웹과 동일한 단일 와인 객체를 받습니다. 웹 소스에서 확인한 필드는
`wineId`, `wineName`, `wineCount`, `position`, `saveDate`, `isEmpty`, `isOpen`,
`myPrice`, `myRating`, `tastingNote`, `inputType` 및 와인 메타데이터입니다.
기존 항목을 수정할 때는 GET으로 받은 항목을 기반으로 필드를 바꿔 전달하세요.
수동 등록은 `inputType=M`, `position=@WN_ROOM_WINE_ONLY_W`,
`saveDate=YYYY-MM-DD`, `isEmpty=N`, `isOpen=N`을 사용합니다.
수정과 삭제에는 조회된 `wineId`를 포함합니다.
와인 저장은 기존 항목을 조회한 뒤 변경할 필드만 지정합니다.
`deviceId`는 서버가 설정된 대상으로 고정합니다.

알림 변경은 대상 기기의 그룹 `10501`을 수정하며 다른 그룹은 유지합니다.
와인 라벨 사진 인식은 별도 Wine-Searcher 외부 서비스와 자격증명을 사용하는 기능으로,
이번 기기 API 구현에 포함하지 않았습니다. 펌웨어 설치, 기기 삭제, 계정 변경도 포함하지 않습니다.

제어 응답이 유실되면 기존과 동일하게 자동 재전송하지 않습니다.
`COMMAND_UNCERTAIN` 또는 `RESULT_PENDING`이면 상태, 예약, 목록을 조회한 후 판단하세요.
