import { useEffect, useState } from 'react'

/**
 * Kalam Pay Gateway website = premium payment page ONLY.
 * Everything else (settings, orders, API, confirmation, logo/brand
 * customization) is in the Android app. This site has no register,
 * login, dashboard or settings. Customer flow: open link -> scan QR /
 * pay the exact set amount -> this page flips to big Payment Success
 * after the app verifies and tells the server.
 */

type PayData = {
  order_id: string
  status: string
  amount: number
  payable_amount: number
  payee_name: string
  upi_id: string
  upi_intent: string
  qr_code_url: string
  expires_at: string
  title?: string
  note?: string
  server_time?: string
  brand_name?: string
  theme_color?: string
  success_message?: string
  logo_url?: string
}

function rupees(n: number) {
  return '₹' + n.toFixed(2)
}

function accentOf(data: PayData | null) {
  const c = (data?.theme_color || '').trim()
  return /^#[0-9A-Fa-f]{6}$/.test(c) ? c : '#1565D8'
}

function BrandHeader({ data }: { data: PayData | null }) {
  const brand = (data?.brand_name || '').trim()
  const logo = (data?.logo_url || '').trim()
  return (
    <div className="flex flex-col items-center">
      {logo ? (
        <img src={logo} alt={brand || 'Logo'} className="logo-pop h-20 w-20 rounded-3xl bg-white object-contain p-1.5 shadow-xl" />
      ) : (
        <div className="logo-pop flex h-20 w-20 items-center justify-center rounded-3xl text-4xl shadow-xl"
          style={{ background: `linear-gradient(135deg, ${accentOf(data)}, #7B1FA2 60%, #FFB300)` }}>
          💸
        </div>
      )}
      <p className="mt-3 text-xs font-extrabold uppercase tracking-[0.22em] text-indigo-200/80">
        {brand || 'Kalam Pay Gateway'}
      </p>
    </div>
  )
}

function Shell({ data, children }: { data: PayData | null; children: React.ReactNode }) {
  const accent = accentOf(data)
  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden px-4 py-8">
      <div className="orb" style={{ width: 340, height: 340, left: '-90px', top: '-90px', background: accent }} />
      <div className="orb" style={{ width: 300, height: 300, right: '-80px', top: '8%', background: '#FFB300', animationDelay: '-4s' }} />
      <div className="orb" style={{ width: 320, height: 320, left: '18%', bottom: '-140px', background: '#0E9F4E', animationDelay: '-8s' }} />
      <div className="pay-card glass relative w-full max-w-md p-7 text-center sm:p-8"
        style={{ boxShadow: `0 24px 60px rgba(0,0,0,.45), 0 0 0 1px ${accent}55, 0 0 42px ${accent}33` }}>
        <div className="pay-card-top" style={{ background: `linear-gradient(90deg, ${accent}, #7B1FA2, #FFB300, #0E9F4E)` }} />
        {children}
      </div>
    </main>
  )
}

function Landing() {
  // Homepage = About + Download APK only (Kalam's ask). Version/size come
  // from /api/app-info so the button always matches the hosted APK.
  const [info, setInfo] = useState<{ version_name: string; size_bytes: number } | null>(null)
  useEffect(() => {
    fetch('/api/app-info', { cache: 'no-store' })
      .then(r => (r.ok ? r.json() : null))
      .then(j => { if (j) setInfo(j) })
      .catch(() => {})
  }, [])
  const version = info?.version_name || '2.5'
  const sizeKb = Math.round((info?.size_bytes || 373323) / 1024)
  return (
    <Shell data={null}>
      <BrandHeader data={null} />
      <h1 className="grad-text mt-2 text-3xl font-extrabold">Kalam Pay Gateway</h1>
      <p className="mt-4 leading-relaxed text-indigo-100/90">
        About: Kalam Pay Gateway is a UPI payment app. Create a payment
        link in the app, customer scans and pays the exact amount, and
        the payment confirms automatically — money goes straight to
        your UPI ID.
      </p>
      <p className="mt-3 leading-relaxed text-indigo-100/90">
        இது ஒரு UPI payment app. App-ல payment link create பண்ணுங்க,
        customer scan பண்ணி exact amount pay பண்ணுவார், payment தானா
        confirm ஆகும். பணம் நேரா உங்க UPI ID-க்கே வரும்.
      </p>
      <a href="/download/apk" download
        className="btn mt-6 w-full text-lg text-white"
        style={{ background: 'linear-gradient(120deg, #1565D8, #0E9F4E)', boxShadow: '0 14px 30px rgba(21,101,216,.4)' }}>
        ⬇️ Download APK
      </a>
      <p className="mt-3 text-sm font-semibold text-indigo-200/80">
        Android app v{version} · {sizeKb} KB
      </p>
      <p className="mt-1 text-xs text-indigo-200/60">
        Android only. If your phone asks, allow install from browser.
      </p>
    </Shell>
  )
}

function PayPage({ orderId }: { orderId: string }) {
  const [data, setData] = useState<PayData | null>(null)
  const [error, setError] = useState('')
  const [now, setNow] = useState(Date.now())
  const [serverOffset, setServerOffset] = useState(0)

  useEffect(() => {
    let alive = true
    let haveData = false
    let inFlight = false
    let seq = 0
    let done = false
    const load = async () => {
      if (!alive || inFlight || done) return
      inFlight = true
      const mySeq = ++seq
      const ctrl = new AbortController()
      const timer = setTimeout(() => ctrl.abort(), 10000)
      try {
        const r = await fetch(`/api/pay/${encodeURIComponent(orderId)}?t=${Date.now()}`,
          { cache: 'no-store', signal: ctrl.signal })
        if (!r.ok) throw new Error(r.status === 404 ? 'Payment link not found' : 'Could not load payment')
        const j = (await r.json()) as PayData
        if (!alive || mySeq !== seq) return
        haveData = true
        setData(j)
        setError('')
        if (j.server_time) setServerOffset(new Date(j.server_time).getTime() - Date.now())
        if (j.status === 'SUCCESS') done = true
      } catch (e) {
        if (alive && !haveData) setError(e instanceof Error ? e.message : 'Could not load payment')
      } finally {
        clearTimeout(timer)
        inFlight = false
      }
    }
    load()
    // Poll even past expiry: a payment verified late in the app must
    // still flip this page to Payment Success without refresh.
    const poll = setInterval(load, 2000)
    const tick = setInterval(() => setNow(Date.now()), 1000)
    const wake = () => { if (document.visibilityState === 'visible') load() }
    document.addEventListener('visibilitychange', wake)
    window.addEventListener('online', wake)
    window.addEventListener('focus', wake)
    return () => {
      alive = false; clearInterval(poll); clearInterval(tick)
      document.removeEventListener('visibilitychange', wake)
      window.removeEventListener('online', wake)
      window.removeEventListener('focus', wake)
    }
  }, [orderId])

  if (error && !data) {
    return (
      <Shell data={null}>
        <div className="text-5xl">⚠️</div>
        <h1 className="mt-3 text-2xl font-extrabold">Kalam Pay Gateway</h1>
        <p className="mt-3 text-rose-200">{error}</p>
        <p className="mt-2 text-sm text-indigo-200/70">Please ask for a new payment link.</p>
      </Shell>
    )
  }

  if (!data) {
    return (
      <Shell data={null}>
        <BrandHeader data={null} />
        <p className="mt-5 text-indigo-100">Loading payment<span className="wait-dots"><span>.</span><span>.</span><span>.</span></span></p>
        <div className="mx-auto mt-5 h-2 w-44 overflow-hidden rounded-full bg-white/10">
          <div className="load-bar h-full w-1/2 rounded-full bg-gradient-to-r from-blue-500 via-purple-500 to-amber-400" />
        </div>
      </Shell>
    )
  }

  const accent = accentOf(data)
  const brand = (data.brand_name || '').trim()
  const title = (data.title || data.note || '').trim()
  const expiresMs = new Date(data.expires_at).getTime()
  const remainMs = Math.max(0, expiresMs - (now + serverOffset))
  const mm = Math.floor(remainMs / 60000)
  const ss = Math.floor((remainMs % 60000) / 1000)
  const countdown = `${mm}:${ss.toString().padStart(2, '0')}`
  const totalWindow = 15 * 60 * 1000
  const remainPct = Math.max(0, Math.min(100, (remainMs / totalWindow) * 100))

  if (data.status === 'SUCCESS') {
    return (
      <Shell data={data}>
        <div className="confetti" aria-hidden="true">
          {Array.from({ length: 26 }).map((_, i) => (
            <span key={i} style={{
              left: `${(i * 37) % 100}%`,
              background: ['#22c55e', '#facc15', '#60a5fa', '#f472b6', accent][i % 5],
              animationDelay: `${(i % 9) * 0.14}s`,
              transform: `rotate(${(i * 53) % 360}deg)`,
            }} />
          ))}
        </div>
        <BrandHeader data={data} />
        <div className="success-ring mx-auto mt-5 flex h-24 w-24 items-center justify-center rounded-full bg-gradient-to-br from-green-400 to-emerald-600 text-6xl font-black text-white shadow-2xl shadow-green-500/50">
          ✓
        </div>
        <h1 className="mt-5 text-4xl font-extrabold text-green-300">Payment Success</h1>
        <p className="mt-3 text-4xl font-black tracking-tight">{rupees(data.payable_amount)}</p>
        <p className="mt-2 text-indigo-100/90">
          Paid to <b>{brand || data.payee_name || 'Kalam Pay Gateway'}</b>
        </p>
        {title && <p className="mt-1 text-sm text-indigo-200/70">{title}</p>}
        <p className="mx-auto mt-5 max-w-xs rounded-2xl bg-green-400/10 px-4 py-3 text-sm font-semibold text-green-200">
          {(data.success_message || '').trim() || 'Thank you! Your payment is confirmed. 🙏'}
        </p>
        <p className="mt-4 text-xs text-indigo-200/60">You can close this page now.</p>
      </Shell>
    )
  }

  if (data.status === 'EXPIRED' || data.status === 'FAILED' || remainMs <= 0) {
    return (
      <Shell data={data}>
        <BrandHeader data={data} />
        <div className="mt-4 text-6xl">⌛</div>
        <h1 className="mt-3 text-3xl font-extrabold text-rose-300">Payment Expired</h1>
        <p className="mt-3 text-indigo-100/90">This payment link has expired.</p>
        <p className="mt-2 text-sm text-indigo-200/70">Please ask for a new payment link. Do not pay this QR.</p>
        <p className="mt-2 text-sm font-semibold text-amber-200">Already paid? Stay on this page — Payment Success will show here automatically.</p>
      </Shell>
    )
  }

  return (
    <Shell data={data}>
      <BrandHeader data={data} />
      <h1 className="mt-2 text-2xl font-extrabold">Scan &amp; Pay</h1>
      <p className="mt-1 text-indigo-100/90">
        Pay to <b>{data.payee_name || brand || 'Kalam Pay Gateway'}</b>
      </p>
      {title && (
        <p className="mx-auto mt-2 w-fit rounded-full bg-white/10 px-3 py-1 text-sm font-semibold text-indigo-100">
          {title}
        </p>
      )}

      <div className="qr-frame mx-auto mt-5 w-fit rounded-[1.6rem] bg-white p-3.5 shadow-2xl"
        style={{ boxShadow: `0 18px 40px rgba(0,0,0,.4), 0 0 0 3px ${accent}` }}>
        <img src={data.qr_code_url} alt="UPI payment QR code" width={260} height={260} className="rounded-xl" />
      </div>
      <p className="mt-3 text-xs font-semibold text-indigo-200/70">
        Scan with GPay · PhonePe · Paytm · any UPI app
      </p>

      <p className="mt-4 text-sm font-semibold text-indigo-200/80">Amount to pay</p>
      <p className="text-5xl font-black tracking-tight" style={{ color: accent === '#1565D8' ? '#fff' : accent }}>
        {rupees(data.payable_amount)}
      </p>
      <p className="mt-1 text-sm font-semibold text-amber-200">Pay this exact amount only.</p>

      <a href={data.upi_intent}
        className="btn mt-5 w-full text-lg text-white"
        style={{ background: `linear-gradient(120deg, ${accent}, #0E9F4E)`, boxShadow: `0 14px 30px ${accent}66` }}>
        ⚡ Pay with UPI App
      </a>

      <div className="mt-6">
        <div className="flex items-center justify-between text-sm">
          <span className="font-semibold text-indigo-100">
            ⏳ Waiting for payment<span className="wait-dots"><span>.</span><span>.</span><span>.</span></span>
          </span>
          <b className={remainMs < 60000 ? 'text-rose-300' : 'text-amber-200'}>{countdown}</b>
        </div>
        <div className="mt-2 h-2 overflow-hidden rounded-full bg-white/10">
          <div className="h-full rounded-full transition-all duration-1000"
            style={{ width: `${remainPct}%`, background: `linear-gradient(90deg, ${accent}, #FFB300)` }} />
        </div>
        <p className="mt-2 text-xs text-indigo-200/60">
          After paying, stay on this page — Payment Success will show automatically.
        </p>
      </div>

      <div className="mt-5 flex items-center justify-center gap-2 text-[11px] font-bold text-indigo-200/70">
        <span className="rounded-full bg-white/10 px-2.5 py-1">🔒 Direct to UPI</span>
        <span className="rounded-full bg-white/10 px-2.5 py-1">✅ Auto confirmation</span>
      </div>
    </Shell>
  )
}

export default function App() {
  const path = window.location.pathname
  const m = path.match(/^\/pay\/([^/]+)\/?$/)
  return (
    <>
      <div className="bg-scene" aria-hidden="true" />
      {m ? <PayPage orderId={decodeURIComponent(m[1])} /> : <Landing />}
    </>
  )
}
