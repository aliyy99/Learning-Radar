import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, LabelList, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { EVIDENCE_COLORS, pct } from '../utils/format'

const AXIS = { fontSize: 12, fill: '#666666' }
const GRID = '#e5e7eb'

const SEGMENTS = [
  { key: 'confirmed', label: 'Recurring pattern', color: EVIDENCE_COLORS.confirmed },
  { key: 'likely', label: 'Likely misconception', color: EVIDENCE_COLORS.likely },
  { key: 'followup', label: 'Follow-up needed', color: EVIDENCE_COLORS.followup },
]

function TooltipBox({ title, rows }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-md">
      <p className="mb-1 font-semibold text-slate-900">{title}</p>
      {rows.map(([swatch, label, value]) => (
        <p key={label} className="flex items-center gap-2 text-slate-700">
          {swatch && <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: swatch }} />}
          <span className="flex-1">{label}</span>
          <span className="tabular-nums font-medium text-slate-900">{value}</span>
        </p>
      ))}
    </div>
  )
}

function ViewToggle({ table, setTable }) {
  return (
    <button className="text-xs font-medium text-brand hover:underline" onClick={() => setTable(!table)}>
      {table ? 'Chart view' : 'Table view'}
    </button>
  )
}

/** Misconception distribution: number of students, horizontal bars stacked by evidence strength. */
export function MisconceptionChart({ distribution, unclear = 0 }) {
  const [table, setTable] = useState(false)
  const data = distribution.filter((d) => d.total > 0).map((d) => ({ ...d, label: `${d.code} · ${d.name}` }))

  return (
    <div>
      <div className="mb-2 flex justify-end">
        <ViewToggle table={table} setTable={setTable} />
      </div>
      {data.length === 0 ? (
        <p className="py-6 text-center text-sm text-slate-500">No error category was found in this assessment.</p>
      ) : table ? (
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-slate-500">
            <tr>
              <th className="py-1">Category</th>
              {SEGMENTS.map((s) => (
                <th key={s.key} className="py-1 text-right">{s.label}</th>
              ))}
              <th className="py-1 text-right">Total</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {data.map((d) => (
              <tr key={d.code}>
                <td className="py-1.5">{d.label}</td>
                {SEGMENTS.map((s) => (
                  <td key={s.key} className="py-1.5 text-right tabular-nums">{d[s.key]}</td>
                ))}
                <td className="py-1.5 text-right font-medium tabular-nums">{d.total}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <ResponsiveContainer width="100%" height={data.length * 44 + 60}>
          <BarChart data={data} layout="vertical" margin={{ top: 4, right: 32, bottom: 4, left: 8 }} barCategoryGap="30%">
            <CartesianGrid horizontal={false} stroke={GRID} />
            <XAxis type="number" allowDecimals={false} tick={AXIS} axisLine={false} tickLine={false} />
            <YAxis type="category" dataKey="label" width={250} tick={AXIS} axisLine={false} tickLine={false} />
            <Tooltip
              cursor={{ fill: '#f1f5f9' }}
              content={({ active, payload }) =>
                active && payload?.length ? (
                  <TooltipBox
                    title={payload[0].payload.label}
                    rows={[
                      ...SEGMENTS.map((s) => [s.color, s.label, payload[0].payload[s.key]]),
                      [null, 'Total students', payload[0].payload.total],
                    ]}
                  />
                ) : null
              }
            />
            <Legend
              content={() => (
                <div className="mt-2 flex flex-wrap justify-center gap-4 text-xs text-slate-800">
                  {SEGMENTS.map((s) => (
                    <span key={s.key} className="flex items-center gap-1.5">
                      <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} />
                      {s.label}
                    </span>
                  ))}
                </div>
              )}
            />
            {SEGMENTS.map((s, i) => (
              <Bar
                key={s.key}
                dataKey={s.key}
                name={s.label}
                stackId="ev"
                fill={s.color}
                stroke="#ffffff"
                strokeWidth={2}
                maxBarSize={24}
                radius={i === SEGMENTS.length - 1 ? [0, 4, 4, 0] : 0}
              >
                {i === SEGMENTS.length - 1 && (
                  <LabelList dataKey="total" position="right" style={{ fontSize: 12, fill: '#191919', fontWeight: 600 }} formatter={(v) => (v ? v : '')} />
                )}
              </Bar>
            ))}
          </BarChart>
        </ResponsiveContainer>
      )}
      {unclear > 0 && (
        <p className="mt-2 text-xs text-slate-500">
          For {unclear} student(s), the cause of at least one answer could not be determined (follow-up recommended).
        </p>
      )}
    </div>
  )
}

/** Correct-answer rate per question/concept (single-series column chart). */
export function QuestionMapChart({ stats }) {
  const [table, setTable] = useState(false)
  const data = stats.map((q) => ({ ...q, rate: q.success_rate === null ? 0 : Math.round(q.success_rate * 100) }))
  return (
    <div>
      <div className="mb-2 flex justify-end">
        <ViewToggle table={table} setTable={setTable} />
      </div>
      {data.length === 0 ? (
        <p className="py-6 text-center text-sm text-slate-500">No error category was found in this assessment.</p>
      ) : table ? (
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-slate-500">
            <tr>
              <th className="py-1">Question</th>
              <th className="py-1">Concept</th>
              <th className="py-1 text-right">Correct</th>
              <th className="py-1 text-right">Rate</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {stats.map((q) => (
              <tr key={q.question_id}>
                <td className="py-1.5 font-medium">{q.label}</td>
                <td className="py-1.5">{q.concept}</td>
                <td className="py-1.5 text-right tabular-nums">{q.correct} / {q.total}</td>
                <td className="py-1.5 text-right tabular-nums">{pct(q.success_rate)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <ResponsiveContainer width="100%" height={260}>
          <BarChart data={data} margin={{ top: 24, right: 8, bottom: 4, left: -16 }}>
            <CartesianGrid vertical={false} stroke={GRID} />
            <XAxis dataKey="label" tick={AXIS} axisLine={{ stroke: GRID }} tickLine={false} />
            <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tick={AXIS} axisLine={false} tickLine={false} unit="%" />
            <Tooltip
              cursor={{ fill: '#f1f5f9' }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null
                const q = payload[0].payload
                return (
                  <TooltipBox
                    title={`${q.label} · ${q.concept}`}
                    rows={[
                      ['#257de0', 'Correct-answer rate', pct(q.success_rate)],
                      [null, 'Correct / total', `${q.correct} / ${q.total}`],
                      ...q.misconceptions.slice(0, 3).map((m) => [null, `${m.code} ${m.name}`, `${m.count} student(s)`]),
                    ]}
                  />
                )
              }}
            />
            <Bar dataKey="rate" fill="#257de0" maxBarSize={24} radius={[4, 4, 0, 0]}>
              <LabelList dataKey="rate" position="top" style={{ fontSize: 12, fill: '#191919', fontWeight: 600 }} formatter={(v) => `${v}%`} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      )}
    </div>
  )
}
