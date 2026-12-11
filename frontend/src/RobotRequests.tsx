import { useEffect, useRef, useState } from 'react';
import { LoaderCircle, RefreshCw, Send } from 'lucide-react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { useSharedState } from './shared-ui';
import { uuid } from './client';
import { robotApi, type RobotHealth, type RobotInfo } from './robot-api';

interface HistoryEntry {
  id: string;
  robot_id: string;
  instruction: string;
  status: 'pending' | 'done' | 'failed';
  reply?: string;
  images?: string[];
  at: string;
}

export function RobotRequests() {
  const [robots, setRobots] = useState<RobotInfo[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [selected, setSelected] = useSharedState('robot.selected', '');
  const [history, setHistory] = useSharedState<HistoryEntry[]>('robot.history', []);
  const [health, setHealth] = useState<RobotHealth | null>(null);
  const [input, setInput] = useState('');
  const sending = useRef(false);
  const pending = history.some(entry => entry.status === 'pending');

  useEffect(() => {
    let cancelled = false;
    robotApi.list()
      .then(list => {
        if (cancelled) return;
        setRobots(list);
        setSelected(previous => previous && list.some(robot => robot.id === previous) ? previous : list[0]?.id || '');
        setLoadFailed(false);
      })
      .catch(() => { if (!cancelled) { setRobots([]); setLoadFailed(true); } });
    return () => { cancelled = true; };
  }, [setSelected]);

  async function refresh() {
    if (!selected || sending.current) return;
    setHealth(null);
    try {
      setHealth(await robotApi.health(selected));
    } catch {
      setHealth({ online: false, reason: '로봇 상태를 확인하지 못했어요.' });
    }
  }

  useEffect(() => { refresh(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [selected]);

  function send(instruction: string) {
    const text = instruction.trim();
    if (!text || !selected || sending.current) return;
    sending.current = true;
    const entry: HistoryEntry = { id: uuid(), robot_id: selected, instruction: text, status: 'pending', at: new Date().toISOString() };
    setHistory(previous => [...previous, entry].slice(-20));
    setInput('');
    robotApi.task(selected, text)
      .then(result => {
        const success = result?.success !== false;
        setHistory(previous => previous.map(item => item.id === entry.id
          ? { ...item, status: success ? 'done' : 'failed', reply: String(result?.message ?? (success ? '명령을 완료했어요.' : '명령이 거부되었어요.')), images: result?.images || [] }
          : item));
      })
      .catch((error: Error) => {
        setHistory(previous => previous.map(item => item.id === entry.id
          ? { ...item, status: 'failed', reply: error.message }
          : item));
      })
      .finally(() => { sending.current = false; });
  }

  return <section className="concierge-page robot-page" aria-labelledby="robot-title">
    <h1 id="robot-title">로봇 요청</h1>
    {robots === null && <p role="status" className="robot-empty">로봇 목록을 불러오는 중…</p>}
    {robots !== null && robots.length === 0 && <p role="status" className="robot-empty">
      {loadFailed ? '로봇 목록을 확인하지 못했어요. 잠시 후 페이지를 다시 열어 주세요.'
        : '등록된 로봇이 없어요. 서버 .env의 ROBOTS_JSON에 로봇을 추가하면 이 탭에서 명령을 보낼 수 있어요.'}
    </p>}
    {robots !== null && robots.length > 0 && <>
      <div className="robot-select" role="tablist" aria-label="로봇 선택">
        {robots.map(robot => <button key={robot.id} type="button" role="tab"
          aria-selected={selected === robot.id}
          className={`robot-option ${selected === robot.id ? 'selected' : ''}`}
          onClick={() => setSelected(robot.id)}>{robot.name}</button>)}
      </div>
      <div className="robot-state">
        <span className={`robot-badge ${health?.online ? 'online' : 'offline'}`}>
          {health === null ? '상태 확인 중' : health.online ? '연결됨' : '연결 안 됨'}
        </span>
        {health && !health.online && health.reason && <span className="robot-reason">{health.reason}</span>}
        <button type="button" className="text-button" onClick={refresh} disabled={!selected || pending}>
          <RefreshCw size={14} /> 상태 갱신
        </button>
      </div>
      <form className="robot-entry" onSubmit={event => { event.preventDefault(); send(input); }}>
        <input value={input} onChange={event => setInput(event.target.value)}
          placeholder="로봇에게 자연어로 명령을 전달하세요 (예: 거실로 이동해)"
          aria-label="로봇 명령" disabled={!selected || !health?.online || pending}
          maxLength={2000} />
        <button type="submit" className="text-button" disabled={!input.trim() || !selected || !health?.online || pending}>
          {pending ? <LoaderCircle size={18} className="spin" /> : <Send size={18} />} 전송
        </button>
      </form>
      {pending && <p role="status" className="robot-progress">명령 실행 중… 로봇 이동은 시간이 걸릴 수 있어요.</p>}
      {history.length > 0 && <ol className="robot-history" aria-label="명령 기록">
        {[...history].reverse().map(entry => <li key={entry.id} className={`robot-message ${entry.status}`}>
          <p className="robot-message-instruction">{entry.instruction}</p>
          {entry.status === 'pending'
            ? <p className="robot-message-reply pending"><LoaderCircle size={15} className="spin" /> 응답을 기다리는 중…</p>
            : <>
              <div className="robot-message-reply markdown"><ReactMarkdown remarkPlugins={[remarkGfm]}>{entry.reply}</ReactMarkdown></div>
              {entry.images && entry.images.length > 0 && <div className="robot-message-images">
                {entry.images.map(image => <img key={image} className="robot-message-image"
                  src={`/api/v1/robot/images/${image}`} alt="로봇이 보낸 이미지" loading="lazy" />)}
              </div>}
            </>}
        </li>)}
      </ol>}
    </>}
  </section>;
}
