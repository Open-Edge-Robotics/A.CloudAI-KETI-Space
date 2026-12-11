export const COURSES: Record<string, { name: string; description: string; minutes?: number }> = {
  none: { name: '선택 안 함', description: '이 칸을 사용하지 않아요' },
  standard: { name: '표준 케어', description: '매일 신는 신발을 산뜻하게' },
  speed: { name: '급속 케어', description: '짧은 시간, 빠르게 리프레시' },
  leather: { name: '가죽 케어', description: '소중한 가죽 신발을 부드럽게' },
  suede: { name: '스웨이드 케어', description: '섬세한 소재에 맞춘 케어' },
  golf: { name: '골프화 케어', description: '라운딩 후 깔끔하게' },
  soccer: { name: '축구화 케어', description: '운동 후 신발을 쾌적하게' },
  sanitary: { name: '강력 살균', description: '신발을 더욱 위생적으로' },
  sanitary_leather: { name: '가죽 살균', description: '가죽 소재에 맞춘 살균' },
  dry: { name: '표준 건조', description: '신발 속 습기를 가볍게' },
  timed_dry: { name: '시간 건조', description: '원하는 시간만큼 건조' },
};
export const DRY_MINUTES = [30, 40, 50, 60, 90, 120, 150];
export const PHASES: Record<string, string> = { NONE: '대기', END: '완료', PRESTEAM: '스팀 준비', STEAM: '스팀 케어', DRY: '건조', DELAY: '예약 대기', COOLING: '마무리', KEEPING: '보관 중' };
export const KIND: Record<string, string> = { red: '레드', white: '화이트', rose: '로제', sparkling: '스파클링', dessert: '디저트' };
export const POSITION: Record<string, string> = { all: '전체 공간', shelf_1: '1번 선반', shelf_2: '2번 선반', shelf_3: '3번 선반', shelf_4: '4번 선반' };
export const MODES: Record<string, string> = { off: '꺼짐', always_on: '항상 켜짐', scheduled: '예약 조명' };
export const COMMANDS: Record<string, string> = {
  'power.set': '슈케어 전원', 'course.set': '코스 설정', 'dual_care.set': '듀얼케어',
  'operation.start': '운전 시작', 'operation.pause': '일시정지', 'operation.resume': '운전 재개', 'operation.stop': '운전 종료',
  'reservation.set': '예약 설정', 'reservation.cancel': '예약 해제', 'keeping.set': '보관 설정',
  'settings.update': '기기 설정', 'panel_courses.set': '패널 코스 순서',
  'temperature.set': '온도 설정', 'light.set': '조명 밝기', 'light_mode.set': '조명 모드',
  'light_schedule.save': '조명 예약 저장', 'light_schedule.delete': '조명 예약 삭제',
  'wine.save': '와인 저장', 'wine.delete': '와인 삭제', 'state.refresh': '상태 새로고침',
  'connection.reconnect': '기기 연결 확인', 'model.refresh': '기기 정보 확인', 'devices.discover': '연결 기기 검색',
};
export const STATUS: Record<string, string> = { queued: '요청 대기', executing: '적용 중', confirmed: '적용 완료', failed: '적용하지 못했어요', uncertain: '결과 확인 필요' };
export function time(value?: string | null) {
  if (!value || Number.isNaN(Date.parse(value))) return '아직 확인 전';
  return new Date(value).toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
}
export function numeric(value?: number | null) { return value == null ? '—' : String(value); }
