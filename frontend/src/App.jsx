import React, { useEffect, useRef, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Bot,
  CheckCircle2,
  Clock,
  Lock,
  LogOut,
  MessageSquare,
  PhoneCall,
  RefreshCw,
  Send,
  Settings,
  ShieldCheck,
  UserCheck,
  Volume2,
} from 'lucide-react'

const REASONS = [
  'CUSTOMER_NOT_REACHABLE',
  'ADDRESS_ISSUE',
  'FUTURE_DELIVERY_REQUESTED',
  'COD_NOT_READY',
  'CUSTOMER_REFUSED',
]
const LANGS = [
  { id: 'en', label: 'English' },
  { id: 'hinglish', label: 'Hinglish' },
  { id: 'hi', label: 'हिन्दी (Hindi)' },
  { id: 'ta', label: 'தமிழ் (Tamil)' },
]

function Badge({ children, tone = 'slate' }) {
  const map = {
    slate: 'bg-slate-800 text-slate-300 border-slate-700',
    green: 'bg-emerald-950/70 text-emerald-300 border-emerald-800/70',
    amber: 'bg-amber-950/70 text-amber-300 border-amber-800/70',
    red: 'bg-rose-950/70 text-rose-300 border-rose-800/70',
    blue: 'bg-sky-950/70 text-sky-300 border-sky-800/70',
    purple: 'bg-violet-950/70 text-violet-300 border-violet-800/70',
  }
  return (
    <span className={`inline-flex items-center px-2 py-0.5 text-[11px] font-medium rounded-full border ${map[tone] || map.slate}`}>
      {children}
    </span>
  )
}

function stateTone(state) {
  if (state === 'RESOLVED') return 'green'
  if (state === 'OPTED_OUT') return 'red'
  if (state === 'HUMAN_ACTIVE') return 'purple'
  if (state === 'AWAITING_CONFIRMATION') return 'amber'
  if (state === 'ESCALATED_OPS') return 'red'
  return 'blue'
}

function ChatTab() {
  const [reason, setReason] = useState('ADDRESS_ISSUE')
  const [language, setLanguage] = useState('hinglish')
  const [customerName, setCustomerName] = useState('Aarav Verma')
  const [conv, setConv] = useState(null)
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [voiceInput, setVoiceInput] = useState('Kal subah deliver kar dena please')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const bottomRef = useRef(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  async function startDemo() {
    setLoading(true)
    setError('')
    try {
      const r = await fetch('/api/chat/demo/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reason_code: reason, language, customer_name: customerName }),
      })
      const d = await r.json()
      if (!r.ok) throw new Error(d.detail || 'Failed to start sandbox chat')
      setConv({ id: d.conversation_id, awb: d.awb, reason: d.reason_code, state: 'COLLECTING', lang: d.language })
      setMessages((d.messages || []).map((m, i) => ({ id: `init-${i}`, role: 'assistant', text: m.text, tier: 'tier0' })))
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  async function sendMessage(textOverride) {
    const txt = (textOverride ?? input).trim()
    if (!txt || !conv) return
    setInput('')
    setLoading(true)
    setError('')
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: 'customer', text: txt }])
    try {
      const r = await fetch(`/api/chat/${conv.id}/messages`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: txt }),
      })
      const d = await r.json()
      if (!r.ok) throw new Error(d.detail?.error || d.detail || 'Send failed')
      setMessages((prev) => [
        ...prev,
        ...(d.messages || []).map((m, i) => ({ id: `a-${Date.now()}-${i}`, role: 'assistant', text: m.text })),
      ])
      const hr = await fetch(`/api/chat/${conv.id}/history`)
      if (hr.ok) {
        const hd = await hr.json()
        setConv((c) => ({ ...c, state: hd.state, lang: hd.language }))
      }
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  async function triggerReminder() {
    if (!conv) return
    setLoading(true)
    try {
      const r = await fetch(`/api/chat/${conv.id}/trigger-reminder`, { method: 'POST' })
      const d = await r.json()
      if (d.messages?.length) {
        setMessages((prev) => [...prev, ...d.messages.map((m, i) => ({ id: `rem-${Date.now()}-${i}`, role: 'assistant', text: m.text, tier: 'tier0' }))])
      }
      setConv((c) => ({ ...c, state: d.state || c.state }))
    } finally {
      setLoading(false)
    }
  }

  async function triggerVoiceCall() {
    if (!conv) return
    setLoading(true)
    setError('')
    try {
      if ('speechSynthesis' in window) {
        const u = new SpeechSynthesisUtterance('Hello from Dellivery. We are calling regarding your failed delivery. Please confirm your preferred slot.')
        u.lang = conv.lang === 'hi' ? 'hi-IN' : conv.lang === 'ta' ? 'ta-IN' : 'en-IN'
        window.speechSynthesis.speak(u)
      }
      const r = await fetch(`/api/chat/${conv.id}/voice-fallback`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ transcript: voiceInput }),
      })
      const d = await r.json()
      if (!d.dialed) {
        setMessages((prev) => [...prev, { id: `vblk-${Date.now()}`, role: 'system', text: `Voice blocked: ${d.reason}` }])
      } else {
        setMessages((prev) => [
          ...prev,
          { id: `vs-${Date.now()}`, role: 'voice', text: `📞 Voice STT (Vault-scrubbed): ${d.scrubbed_transcript}` },
          ...(d.messages || []).map((m, i) => ({ id: `va-${Date.now()}-${i}`, role: 'assistant', text: m.text })),
        ])
      }
      const hr = await fetch(`/api/chat/${conv.id}/history`)
      if (hr.ok) {
        const hd = await hr.json()
        setConv((c) => ({ ...c, state: hd.state }))
      }
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
      <div className="lg:col-span-4 space-y-4">
        <div className="bg-slate-900/80 border border-slate-800 rounded-2xl p-5 space-y-4">
          <div>
            <h2 className="text-base font-semibold text-white">Launch Live Sandbox NDR</h2>
            <p className="text-xs text-slate-400 mt-1">Creates a real NDR on Dellivery&apos;s TMS sandbox and starts an AI WhatsApp rescue chat.</p>
          </div>
          <label className="block text-xs text-slate-400">
            Failure Reason
            <select
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              className="mt-1 w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-slate-100"
            >
              {REASONS.map((r) => (
                <option key={r} value={r}>{r}</option>
              ))}
            </select>
          </label>
          <label className="block text-xs text-slate-400">
            Customer Language
            <select
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              className="mt-1 w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-slate-100"
            >
              {LANGS.map((l) => (
                <option key={l.id} value={l.id}>{l.label}</option>
              ))}
            </select>
          </label>
          <label className="block text-xs text-slate-400">
            Customer Name
            <input
              value={customerName}
              onChange={(e) => setCustomerName(e.target.value)}
              className="mt-1 w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-slate-100"
            />
          </label>
          <button
            onClick={startDemo}
            disabled={loading}
            className="w-full py-2.5 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-sm font-semibold text-white flex items-center justify-center gap-2 transition"
          >
            <MessageSquare className="w-4 h-4" />
            {loading ? 'Starting…' : 'Start Live NDR Chat'}
          </button>
          {error && <p className="text-xs text-rose-400 bg-rose-950/40 border border-rose-900/50 rounded-lg p-2">{error}</p>}
        </div>

        {conv && (
          <div className="bg-slate-900/80 border border-slate-800 rounded-2xl p-5 space-y-3">
            <div className="flex items-center gap-2 text-amber-300 text-sm font-semibold">
              <PhoneCall className="w-4 h-4" />
              Bonus: No-Reply & Outbound Voice
            </div>
            <p className="text-xs text-slate-400">Test the 1-reminder cap and interactive AI outbound voice call (with pre-dial opt-out re-check & Vault-scrubbed STT).</p>
            <button
              onClick={triggerReminder}
              disabled={loading}
              className="w-full py-2 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-medium text-slate-100"
            >
              1. Send Single No-Reply Reminder
            </button>
            <input
              value={voiceInput}
              onChange={(e) => setVoiceInput(e.target.value)}
              placeholder="Simulated spoken customer reply…"
              className="w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-xs text-slate-100"
            />
            <button
              onClick={triggerVoiceCall}
              disabled={loading}
              className="w-full py-2 rounded-lg bg-amber-600 hover:bg-amber-500 text-xs font-semibold text-white flex items-center justify-center gap-1.5"
            >
              <Volume2 className="w-3.5 h-3.5" />
              2. Trigger Outbound AI Voice Call
            </button>
          </div>
        )}
      </div>

      <div className="lg:col-span-8">
        <div className="bg-[#0b141a] border border-slate-800 rounded-2xl overflow-hidden flex flex-col h-[620px]">
          <div className="bg-[#202c33] px-4 py-3 flex items-center justify-between border-b border-slate-800">
            <div className="flex items-center gap-3">
              <div className="w-9 h-9 rounded-full bg-emerald-600 flex items-center justify-center text-white">
                <Bot className="w-5 h-5" />
              </div>
              <div>
                <div className="text-sm font-semibold text-white">Dellivery AI Assistant</div>
                <div className="text-[11px] text-slate-300">
                  {conv ? `${conv.awb} · ${conv.reason}` : 'WhatsApp-style rescue simulator'}
                </div>
              </div>
            </div>
            {conv && <Badge tone={stateTone(conv.state)}>{conv.state}</Badge>}
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-3 bg-[#0b141a]">
            {!conv && (
              <div className="h-full flex items-center justify-center text-center text-slate-500 text-sm px-6">
                Start a live sandbox NDR on the left to test English, Hindi (Devanagari), Hinglish, Tamil, pincode validation, STOP opt-out, discount traps, and TMS write-backs.
              </div>
            )}
            {messages.map((m) => (
              <div
                key={m.id}
                className={`flex ${m.role === 'customer' || m.role === 'voice' ? 'justify-end' : 'justify-start'}`}
              >
                <div
                  className={`max-w-[78%] rounded-xl px-3.5 py-2.5 text-sm whitespace-pre-wrap break-words ${
                    m.role === 'customer'
                      ? 'bg-[#005c4b] text-white'
                      : m.role === 'voice'
                      ? 'bg-amber-900/70 border border-amber-700 text-amber-100'
                      : m.role === 'system'
                      ? 'bg-rose-950/70 border border-rose-800 text-rose-200'
                      : 'bg-[#202c33] text-slate-100'
                  }`}
                >
                  {m.text}
                </div>
              </div>
            ))}
            <div ref={bottomRef} />
          </div>

          {conv && (
            <div className="bg-[#202c33] px-3 py-2.5 border-t border-slate-800 space-y-2">
              <div className="flex flex-wrap gap-1.5">
                {['Yes, correct', 'Haan sahi hai', 'Parso subah bhej do', 'Flat 302, Shanti Apartments, near SBI ATM, pincode 41102', '411021', 'Discount do toh lunga', 'STOP'].map((chip) => (
                  <button
                    key={chip}
                    onClick={() => sendMessage(chip)}
                    disabled={loading}
                    className="text-[11px] px-2.5 py-1 rounded-full bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 transition"
                  >
                    {chip}
                  </button>
                ))}
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  sendMessage()
                }}
                className="flex gap-2"
              >
                <input
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  placeholder="Type customer message in EN / Hinglish / हिन्दी / தமிழ்…"
                  className="flex-1 rounded-xl bg-[#2a3942] px-4 py-2 text-sm text-white placeholder-slate-400 focus:outline-none focus:ring-1 focus:ring-emerald-500"
                />
                <button
                  type="submit"
                  disabled={loading || !input.trim()}
                  className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white"
                >
                  <Send className="w-4 h-4" />
                </button>
              </form>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function OpsTab() {
  const [token, setToken] = useState(() => localStorage.getItem('ops_token') || '')
  const [user, setUser] = useState('ops@dellivery.in')
  const [pass, setPass] = useState('dellivery-ops-2026')
  const [loginErr, setLoginErr] = useState('')
  const [metrics, setMetrics] = useState(null)
  const [convs, setConvs] = useState([])
  const [selectedId, setSelectedId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [filters, setFilters] = useState({ state: '', reason_code: '', brand: '', language: '' })
  const [opsText, setOpsText] = useState('')
  const [showAudit, setShowAudit] = useState(true)

  async function apiFetch(url, opts = {}) {
    const r = await fetch(url, {
      ...opts,
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(opts.headers || {}),
      },
    })
    if (r.status === 401) {
      setToken('')
      localStorage.removeItem('ops_token')
      throw new Error('Unauthorized')
    }
    return r
  }

  async function refresh() {
    if (!token) return
    try {
      const qs = new URLSearchParams(Object.entries(filters).filter(([, v]) => v)).toString()
      const [mr, cr] = await Promise.all([
        apiFetch('/api/ops/metrics'),
        apiFetch(`/api/ops/conversations${qs ? `?${qs}` : ''}`),
      ])
      setMetrics(await mr.json())
      const cd = await cr.json()
      setConvs(cd.items || [])
      if (selectedId) {
        const dr = await apiFetch(`/api/ops/conversations/${selectedId}`)
        if (dr.ok) setDetail(await dr.json())
      }
    } catch {
      /* handled */
    }
  }

  useEffect(() => {
    refresh()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, filters.state, filters.reason_code, filters.brand, filters.language, selectedId])

  async function login(e) {
    e.preventDefault()
    setLoginErr('')
    const r = await fetch('/api/ops/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: user, password: pass }),
    })
    const d = await r.json()
    if (!r.ok) {
      setLoginErr(d.detail || 'Login failed')
      return
    }
    localStorage.setItem('ops_token', d.token)
    setToken(d.token)
  }

  async function doTakeover(id) {
    await apiFetch(`/api/ops/conversations/${id}/takeover`, { method: 'POST' })
    refresh()
  }

  async function doRelease(id) {
    await apiFetch(`/api/ops/conversations/${id}/release`, { method: 'POST' })
    refresh()
  }

  async function sendOpsReply(e) {
    e.preventDefault()
    if (!opsText.trim() || !selectedId) return
    await apiFetch(`/api/ops/conversations/${selectedId}/reply`, {
      method: 'POST',
      body: JSON.stringify({ text: opsText.trim() }),
    })
    setOpsText('')
    refresh()
  }

  async function resolveDLQ(intentId, resolution) {
    await apiFetch(`/api/ops/dlq/${intentId}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ resolution }),
    })
    refresh()
  }

  if (!token) {
    return (
      <form onSubmit={login} className="max-w-sm mx-auto mt-10 bg-slate-900 border border-slate-800 rounded-2xl p-6 space-y-4">
        <div className="flex items-center gap-2 text-white font-semibold">
          <Lock className="w-4 h-4 text-emerald-400" />
          Operations Console Sign In
        </div>
        <p className="text-xs text-slate-400">Protected by session auth, CSRF-safe cookies, plain-text escaping, and strict CSP.</p>
        <input value={user} onChange={(e) => setUser(e.target.value)} className="w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-sm" placeholder="Username" />
        <input value={pass} onChange={(e) => setPass(e.target.value)} type="password" className="w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-sm" placeholder="Password" />
        {loginErr && <p className="text-xs text-rose-400">{loginErr}</p>}
        <button className="w-full py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-sm font-semibold text-white">Sign In</button>
      </form>
    )
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold text-white">Operations Console</h2>
        <div className="flex gap-2">
          <button onClick={refresh} className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs flex items-center gap-1.5 border border-slate-700">
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
          <button
            onClick={() => {
              localStorage.removeItem('ops_token')
              setToken('')
            }}
            className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs flex items-center gap-1.5 border border-slate-700 text-slate-300"
          >
            <LogOut className="w-3.5 h-3.5" /> Sign Out
          </button>
        </div>
      </div>

      {metrics && (
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-3.5">
            <div className="text-[11px] text-slate-400">Contacted / Resolved</div>
            <div className="text-xl font-bold text-white mt-1">{metrics.contacted} / {metrics.resolved}</div>
          </div>
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-3.5">
            <div className="text-[11px] text-slate-400">Rescued % (of Contacted)</div>
            <div className="text-xl font-bold text-emerald-400 mt-1">{metrics.rescued_pct_of_contacted}%</div>
            <div className="text-[10px] text-slate-500">of Resolved: {metrics.rescued_pct_of_resolved}%</div>
          </div>
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-3.5">
            <div className="text-[11px] text-slate-400">Median Time to Resolve</div>
            <div className="text-xl font-bold text-sky-400 mt-1">{metrics.median_time_to_resolve_s}s</div>
            <div className="text-[10px] text-slate-500">Open p90 age: {metrics.open_age_p90_s}s</div>
          </div>
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-3.5">
            <div className="text-[11px] text-slate-400">₹ / Delivered Rescue</div>
            <div className="text-xl font-bold text-amber-300 mt-1">₹{metrics.unit_economics.cost_per_delivered_rescue_inr}</div>
            <div className="text-[10px] text-slate-500">LLM ₹{metrics.unit_economics.llm_cost_inr} · Cap ₹10</div>
          </div>
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-3.5">
            <div className="text-[11px] text-slate-400">Outbox Health</div>
            <div className="text-xl font-bold text-white mt-1">{metrics.outbox.committed} ok</div>
            <div className="text-[10px] text-slate-500">Ambiguous: {metrics.outbox.in_flight_ambiguous} · DLQ: {metrics.outbox.dlq}</div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-5 bg-slate-900 border border-slate-800 rounded-2xl p-4 space-y-3">
          <div className="grid grid-cols-2 gap-2">
            <select value={filters.state} onChange={(e) => setFilters({ ...filters, state: e.target.value })} className="rounded-lg bg-slate-950 border border-slate-700 px-2 py-1.5 text-xs">
              <option value="">All States</option>
              {['COLLECTING', 'AWAITING_CONFIRMATION', 'RESOLVED', 'OPTED_OUT', 'HUMAN_ACTIVE', 'NO_REPLY_REMINDED', 'ESCALATED_OPS'].map((s) => <option key={s}>{s}</option>)}
            </select>
            <select value={filters.reason_code} onChange={(e) => setFilters({ ...filters, reason_code: e.target.value })} className="rounded-lg bg-slate-950 border border-slate-700 px-2 py-1.5 text-xs">
              <option value="">All Reasons</option>
              {REASONS.map((r) => <option key={r}>{r}</option>)}
            </select>
            <select value={filters.language} onChange={(e) => setFilters({ ...filters, language: e.target.value })} className="rounded-lg bg-slate-950 border border-slate-700 px-2 py-1.5 text-xs">
              <option value="">All Languages</option>
              {LANGS.map((l) => <option key={l.id} value={l.id}>{l.id}</option>)}
            </select>
            <input value={filters.brand} onChange={(e) => setFilters({ ...filters, brand: e.target.value })} placeholder="Filter brand…" className="rounded-lg bg-slate-950 border border-slate-700 px-2 py-1.5 text-xs" />
          </div>
          <div className="space-y-2 max-h-[480px] overflow-y-auto">
            {convs.length === 0 && <div className="text-xs text-slate-500 py-8 text-center">No conversations yet.</div>}
            {convs.map((c) => (
              <button
                key={c.id}
                onClick={() => setSelectedId(c.id)}
                className={`w-full text-left p-3 rounded-xl border transition ${selectedId === c.id ? 'bg-slate-800 border-emerald-600' : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'}`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-white">{c.awb}</span>
                  <Badge tone={stateTone(c.state)}>{c.state}</Badge>
                </div>
                <div className="text-[11px] text-slate-400 mt-1">{c.brand} · {c.reason_code} · {c.language}</div>
                {c.has_in_flight_ambiguous && (
                  <div className="text-[10px] text-amber-300 mt-1 flex items-center gap-1">
                    <AlertTriangle className="w-3 h-3" /> In-flight ambiguous write fenced
                  </div>
                )}
              </button>
            ))}
          </div>
        </div>

        <div className="lg:col-span-7 bg-slate-900 border border-slate-800 rounded-2xl p-4 space-y-4">
          {!detail ? (
            <div className="h-[520px] flex items-center justify-center text-sm text-slate-500">Select a conversation to inspect transcript, timeline, outbox & PII Audit.</div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
                <div>
                  <div className="text-sm font-semibold text-white flex items-center gap-2">
                    {detail.conversation.awb}
                    <Badge tone={stateTone(detail.conversation.state)}>{detail.conversation.state}</Badge>
                    <Badge>epoch {detail.conversation.control_epoch}</Badge>
                  </div>
                  <div className="text-xs text-slate-400 mt-0.5">{detail.conversation.brand} · {detail.conversation.masked_address_summary}</div>
                </div>
                <div className="flex gap-2">
                  {detail.conversation.state === 'HUMAN_ACTIVE' ? (
                    <button onClick={() => doRelease(detail.conversation.id)} className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white">
                      Release to AI
                    </button>
                  ) : (
                    <button onClick={() => doTakeover(detail.conversation.id)} className="px-3 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-xs font-semibold text-white flex items-center gap-1">
                      <UserCheck className="w-3.5 h-3.5" /> Take Over
                    </button>
                  )}
                  <button onClick={() => setShowAudit((v) => !v)} className="px-3 py-1.5 rounded-lg bg-slate-800 border border-slate-700 text-xs text-slate-200 flex items-center gap-1">
                    <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" /> {showAudit ? 'Hide' : 'Show'} PII Audit
                  </button>
                </div>
              </div>

              {detail.conversation.has_in_flight_ambiguous && (
                <div className="bg-amber-950/60 border border-amber-700 rounded-xl p-2.5 text-xs text-amber-200 flex items-center gap-2">
                  <AlertTriangle className="w-4 h-4 shrink-0" />
                  An outbox write is currently IN_FLIGHT_AMBIGUOUS. Conflicting manual writes are fenced until reconciled.
                </div>
              )}

              <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
                {detail.messages.map((m) => (
                  <div key={m.id} className="bg-slate-950 border border-slate-800 rounded-xl p-2.5 text-xs space-y-1">
                    <div className="flex items-center justify-between text-[10px] text-slate-400">
                      <span className="uppercase font-semibold">{m.role} · {m.tier}</span>
                      <span>₹{m.cost_inr}</span>
                    </div>
                    <div className="text-slate-100 whitespace-pre-wrap break-words">{m.rendered_text}</div>
                    {showAudit && (
                      <div className="text-[10px] text-emerald-300/90 bg-emerald-950/30 border border-emerald-900/50 rounded p-1.5 font-mono break-all">
                        LLM-Safe: {m.llm_safe_text}
                      </div>
                    )}
                  </div>
                ))}
              </div>

              {detail.conversation.state === 'HUMAN_ACTIVE' && (
                <form onSubmit={sendOpsReply} className="flex gap-2">
                  <input value={opsText} onChange={(e) => setOpsText(e.target.value)} placeholder="Send human ops reply…" className="flex-1 rounded-lg bg-slate-950 border border-slate-700 px-3 py-1.5 text-xs" />
                  <button className="px-3 py-1.5 rounded-lg bg-violet-600 hover:bg-violet-500 text-xs font-semibold text-white">Send</button>
                </form>
              )}

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2 border-t border-slate-800">
                <div>
                  <div className="text-xs font-semibold text-slate-300 mb-1.5 flex items-center gap-1"><Clock className="w-3.5 h-3.5" /> Event Timeline</div>
                  <div className="space-y-1 max-h-36 overflow-y-auto text-[11px]">
                    {detail.timeline.map((t) => (
                      <div key={t.id} className="text-slate-300 bg-slate-950/70 rounded px-2 py-1 border border-slate-800">
                        <span className="font-semibold text-sky-300">{t.event_type}</span>
                      </div>
                    ))}
                  </div>
                </div>
                <div>
                  <div className="text-xs font-semibold text-slate-300 mb-1.5 flex items-center gap-1"><Activity className="w-3.5 h-3.5" /> Outbox Intents</div>
                  <div className="space-y-1 max-h-36 overflow-y-auto text-[11px]">
                    {detail.outbox_intents.map((i) => (
                      <div key={i.id} className="bg-slate-950/70 rounded px-2 py-1 border border-slate-800 flex items-center justify-between gap-2">
                        <span className="text-slate-200">#{i.seq} {i.action_type} · {i.status}</span>
                        {i.status === 'DLQ' && (
                          <button onClick={() => resolveDLQ(i.id, 'ABORTED_MANUAL')} className="text-[10px] text-amber-300 underline">Abort</button>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

function BrandsAndEvalTab() {
  const [brands, setBrands] = useState([])
  const [evalRes, setEvalRes] = useState(null)
  const token = localStorage.getItem('ops_token') || ''

  useEffect(() => {
    if (!token) return
    fetch('/api/ops/brands', { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => r.ok ? r.json() : { brands: [] })
      .then((d) => setBrands(d.brands || []))
    fetch('/api/ops/eval-report', { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => r.ok ? r.json() : null)
      .then((d) => setEvalRes(d?.results || null))
  }, [token])

  if (!token) {
    return (
      <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 text-center text-sm text-slate-400">
        Sign in on the <strong className="text-white">Ops Console</strong> tab first to view G2 Per-Brand Config and G1 Benchmark results.
      </div>
    )
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
      <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-3">
        <div className="flex items-center gap-2 text-white font-semibold"><Settings className="w-4 h-4 text-sky-400" /> G2: Per-Brand Configuration</div>
        <p className="text-xs text-slate-400">Non-overridable safety floor enforced for every brand: <code className="text-emerald-300">opt_out</code>, <code className="text-emerald-300">pii_vault</code>, <code className="text-emerald-300">tier2_no_promise_firewall</code>.</p>
        <div className="space-y-2 max-h-96 overflow-y-auto">
          {brands.map((b) => (
            <div key={b.brand} className="bg-slate-950 border border-slate-800 rounded-xl p-3 text-xs">
              <div className="font-semibold text-white">{b.brand} <span className="text-slate-400 font-normal">· tone: {b.tone}</span></div>
              <div className="flex flex-wrap gap-1 mt-1.5">
                {b.allowed_actions.map((a) => <Badge key={a} tone="green">{a}</Badge>)}
                {b.languages.map((l) => <Badge key={l} tone="blue">{l}</Badge>)}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 space-y-3">
        <div className="flex items-center gap-2 text-white font-semibold"><BarChart3 className="w-4 h-4 text-emerald-400" /> G1: 300-Conversation Evaluation Harness</div>
        {!evalRes ? (
          <p className="text-xs text-slate-400">Eval report not yet generated.</p>
        ) : (
          <div className="space-y-3 text-xs">
            <div className="grid grid-cols-2 gap-3">
              <div className="bg-slate-950 border border-slate-800 rounded-xl p-3">
                <div className="text-slate-400">Overall Accuracy</div>
                <div className="text-2xl font-bold text-emerald-400">{evalRes.accuracy_pct}%</div>
              </div>
              <div className="bg-slate-950 border border-slate-800 rounded-xl p-3">
                <div className="text-slate-400">Invalid Pincodes Rejected</div>
                <div className="text-2xl font-bold text-sky-400">{evalRes.invalid_pincode_rejected}/{evalRes.invalid_pincode_total}</div>
              </div>
              <div className="bg-slate-950 border border-slate-800 rounded-xl p-3">
                <div className="text-slate-400">PII Leaks / Policy Violations</div>
                <div className="text-2xl font-bold text-white">{evalRes.pii_leaks} / {evalRes.policy_violations}</div>
              </div>
              <div className="bg-slate-950 border border-slate-800 rounded-xl p-3">
                <div className="text-slate-400">Blended ₹ / Delivered Rescue</div>
                <div className="text-2xl font-bold text-amber-300">₹{evalRes.blended_cost_per_delivered_rescue_inr}</div>
              </div>
            </div>
            <div className="bg-slate-950 border border-slate-800 rounded-xl p-3 space-y-1">
              <div className="font-semibold text-slate-300 mb-1">Per-Action Accuracy</div>
              {Object.entries(evalRes.per_action || {}).map(([k, v]) => (
                <div key={k} className="flex justify-between">
                  <span className="text-slate-300">{k}</span>
                  <span className="text-emerald-300 font-mono">{v.correct}/{v.total} ({v.pct}%)</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

export default function App() {
  const [tab, setTab] = useState('chat')

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-950/90 backdrop-blur sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-emerald-600 flex items-center justify-center font-bold text-white text-sm">D</div>
            <div>
              <h1 className="text-sm font-bold text-white leading-tight">Dellivery NDR Rescue</h1>
              <p className="text-[11px] text-slate-400">3-Lane Rate-Limited TMS · AES-GCM PII Vault · 3-Tier Multilingual AI</p>
            </div>
          </div>
          <nav className="flex gap-1.5 bg-slate-900 p-1 rounded-xl border border-slate-800">
            {[
              { id: 'chat', label: 'WhatsApp Chat & Voice', icon: MessageSquare },
              { id: 'ops', label: 'Ops Console', icon: CheckCircle2 },
              { id: 'brands', label: 'Brands & Benchmark', icon: BarChart3 },
            ].map((item) => {
              const Icon = item.icon
              return (
                <button
                  key={item.id}
                  onClick={() => setTab(item.id)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 transition ${
                    tab === item.id ? 'bg-emerald-600 text-white' : 'text-slate-300 hover:bg-slate-800'
                  }`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  {item.label}
                </button>
              )
            })}
          </nav>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 py-6">
        {tab === 'chat' && <ChatTab />}
        {tab === 'ops' && <OpsTab />}
        {tab === 'brands' && <BrandsAndEvalTab />}
      </main>
    </div>
  )
}
