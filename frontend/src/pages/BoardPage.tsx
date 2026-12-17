import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import type { Entry } from '../api/types'
import { Icon } from '../components/Icon'
import { QueueQrImage } from '../components/QueueQrImage'
import { ErrorBox, LiveDot, Skeleton, StatusBadge } from '../components/ui'
import { formatTime, formatWait, labsShort } from '../format'
import { useAuth } from '../hooks/useAuth'
import { useNow } from '../hooks/useNow'
import { useQueueState } from '../hooks/useQueueState'

const PINNED_COUNT = 5
const SCROLL_PX_PER_SECOND = 30

/** Режим проектора: крупная очередь для экрана в аудитории. Обновляется сама. */
export function BoardPage() {
  const queueId = Number(useParams().id)
  const { user } = useAuth()
  const { data, error, live } = useQueueState(queueId)
  const now = useNow(1000)

  if (error) return <ErrorBox error={error} />
  if (!data) return <Skeleton lines={6} />

  const joinUrl = `${window.location.origin}/queues/${queueId}/join`

  return (
    <div className="board">
      {user?.role === 'teacher' && (
        <Link to={`/teacher/queues/${queueId}`} className="back board-back">
          <Icon name="arrowLeft" size={16} /> К управлению очередью
        </Link>
      )}
      <header className="board-head">
        <div>
          <h1>{data.queue.discipline_title}</h1>
          <p>
            {data.queue.teacher_name} · до {formatTime(data.queue.ends_at)}
          </p>
        </div>
        <div className="board-clock">
          {now.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })}
          <LiveDot live={live} />
        </div>
      </header>

      <div className="board-grid">
        <section className="board-now">
          <h2>Сдают</h2>
          {data.in_progress.length > 0 ? (
            <div className="board-current-list">
              <BoardScroller key={queueId} label="Студенты, которые сдают">
                <ul>
                  {data.in_progress.map((entry) => (
                    <li key={entry.id} className="board-current">
                      <b title={entry.student_name}>{entry.student_name}</b>
                      <StatusBadge status={entry.status} />
                    </li>
                  ))}
                </ul>
              </BoardScroller>
            </div>
          ) : (
            <p className="board-empty">—</p>
          )}
          <div className="board-join">
            {data.queue.status === 'open' ? (
              <>
                <b>Сканируйте для записи</b>
                <QueueQrImage key={joinUrl} joinUrl={joinUrl} />
              </>
            ) : (
              <b>Запись закрыта</b>
            )}
            <span>Проверено: {data.finished_count}</span>
          </div>
        </section>

        <section className="board-list">
          <h2>Очередь · {data.waiting.length}</h2>
          {data.waiting.length === 0 && <p className="board-empty">Очередь пуста</p>}
          <ol>
            {data.waiting.slice(0, PINNED_COUNT).map((entry) => (
              <BoardQueueRow key={entry.id} entry={entry} />
            ))}
          </ol>
          {data.waiting.length > PINNED_COUNT && (
            <BoardScroller key={queueId} label="Очередь с шестого места">
              <ol start={PINNED_COUNT + 1}>
                {data.waiting.slice(PINNED_COUNT).map((entry) => (
                  <BoardQueueRow key={entry.id} entry={entry} />
                ))}
              </ol>
            </BoardScroller>
          )}
        </section>
      </div>
    </div>
  )
}

function BoardQueueRow({ entry }: { entry: Entry }) {
  const isNext = entry.position === 1
  const wait = (entry.wait_minutes ?? 0) > 0 ? formatWait(entry.wait_minutes) : ''
  return (
    <li className={isNext ? 'board-next' : undefined}>
      <span className="board-pos">{entry.position}</span>
      <span className="board-name">
        {entry.student_name}
        <small>{labsShort(entry.labs)}</small>
      </span>
      {isNext && <span className="board-next-label">Следующий</span>}
      {wait && <span className="board-wait">{wait}</span>}
    </li>
  )
}

function BoardScroller({ children, label }: { children: ReactNode; label: string }) {
  const viewport = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const [duration, setDuration] = useState(0)
  const [paused, setPaused] = useState(false)

  useEffect(() => {
    const container = viewport.current
    const rows = list.current
    if (!container || !rows) return
    const measure = () => {
      const height = rows.getBoundingClientRect().height
      setDuration(
        height - container.getBoundingClientRect().height > 1 ? height / SCROLL_PX_PER_SECOND : 0,
      )
    }

    const observer = new ResizeObserver(measure)
    observer.observe(container)
    observer.observe(rows)
    measure()
    return () => observer.disconnect()
  }, [])

  const scrolling = duration > 0 && !paused
  const action = paused ? 'Продолжить прокрутку' : 'Остановить прокрутку'
  return (
    <>
      <div
        className={`board-queue-viewport${scrolling ? ' board-queue-scrolling' : ''}`}
        ref={viewport}
        role="region"
        aria-label={label}
        tabIndex={duration > 0 ? 0 : undefined}
      >
        <div className="board-queue-track" style={{ animationDuration: `${duration}s` }}>
          <div ref={list}>{children}</div>
          {scrolling && (
            <div className="board-queue-repeat" aria-hidden="true">
              {children}
            </div>
          )}
        </div>
      </div>
      {duration > 0 && (
        <button
          className="btn btn-sm board-scroll-toggle"
          aria-label={`${action}. ${label}`}
          onClick={() => {
            if (paused && viewport.current) viewport.current.scrollTop = 0
            setPaused(!paused)
          }}
        >
          {action}
        </button>
      )}
    </>
  )
}
