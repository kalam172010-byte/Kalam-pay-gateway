import { useEffect, useState } from 'react'

/**
 * Kalam Pay Gateway website = payment page ONLY.
 * Everything else (settings, orders, API, confirmation) is in the Android
 * app. This site has no register, login, dashboard or settings.
 * Customer flow: open link -> scan QR / pay exact amount -> this page
 * flips to big Payment Success after the app verifies and tells the server.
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
}

function rupees(n: number) {
  return '₹' + n.toFixed(2)
}

function Landing() {
  return (
    <main className="min-h-screen flex items-center justify-center px-5 py-10">
      <div className="glass max-w-md w-full p-8 text-center">
        <div className="text-5xl mb-4">💸</div>
        <h1 className="text-3xl font-extrabold grad-text">Kalam Pay Gateway</h1>
        <p className="mt-4 text-indigo-100/90 leading-relaxed">
          Payment links are created in the Kalam Pay Gateway app.
          Customers: open the payment link you received to pay.
        </p>
        <p className="mt-3 text-sm text-indigo-200/70">
          Everything — orders, settings, API and payment confirmation —
          is inside the app. This website only shows the payment page.
        </p>
      </div>
    </main>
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
    const load = async () => {
      try {
        const r = await fetch(`/api/pay/${encodeURIComponent(orderId)}`)
        if (!r.ok) throw new Error(r.status === 404 ? 'Payment link not found' : 'Could not load payment')
        const j = (await r.json()) as PayData
        if (!alive) return
        haveData = true
        setData(j)
        setError('')
        if (j.server_time) setServerOffset(new Date(j.server_time).getTime() - Date.now())
      } catch (e) {
        if (alive && !haveData) setError(e instanceof Error ? e.message : 'Could not load payment')
      }
    }
    load()
    const poll = setInterval(load, 3000)
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => { alive = false; clearInterval(poll); clearInterval(tick) }
  }, [orderId])

  if (error && !data) {
    return (
      <main className="min-h-screen flex items-center justify-center px-5 py-10">
        <div className="glass max-w-md w-full p-8 text-center">
          <div className="text-5xl mb-4">⚠️</div>
          <h1 className="text-2xl font-extrabold">Kalam Pay Gateway</h1>
          <p className="mt-3 text-rose-200">{error}</p>
          <p className="mt-2 text-sm text-indigo-200/70">Please ask for a new payment link.</p>
        </div>
      </main>
    )
  }

  if (!data) {
    return (
      <main className="min-h-screen flex items-center justify-center px-5 py-10">
        <div className="glass max-w-md w-full p-8 text-center">
          <div className="text-5xl mb-4">💸</div>
          <p className="text-indigo-100">Loading payment…</p>
        </div>
      </main>
    )
  }

  const title = (data.title || data.note || '').trim()
  const expiresMs = new Date(data.expires_at).getTime()
  const remainMs = Math.max(0, expiresMs - (now + serverOffset))
  const mm = Math.floor(remainMs / 60000)
  const ss = Math.floor((remainMs % 60000) / 1000)
  const countdown = `${mm}:${ss.toString().padStart(2, '0')}`

  if (data.status === 'SUCCESS') {
    return (
      <main className="min-h-screen flex items-center justify-center px-5 py-10">
        <div className="glass max-w-md w-full p-10 text-center">
          <div className="mx-auto mb-5 flex h-24 w-24 items-center justify-center rounded-full bg-green-500 text-6xl shadow-lg shadow-green-500/50">✓</div>
          <h1 className="text-4xl font-extrabold text-green-300">Payment Success</h1>
          <p className="mt-4 text-3xl font-bold">{rupees(data.payable_amount)}</p>
          <p className="mt-2 text-indigo-100/90">Paid to {data.payee_name || 'Kalam Pay Gateway'}</p>
          {title && <p className="mt-1 text-sm text-indigo-200/70">{title}</p>}
          <p className="mt-5 text-sm text-indigo-200/70">You can close this page. Thank you! 🙏</p>
        </div>
      </main>
    )
  }

  if (data.status === 'EXPIRED' || data.status === 'FAILED' || remainMs <= 0) {
    return (
      <main className="min-h-screen flex items-center justify-center px-5 py-10">
        <div className="glass max-w-md w-full p-10 text-center">
          <div className="text-6xl mb-4">⌛</div>
          <h1 className="text-3xl font-extrabold text-rose-300">Payment Expired</h1>
          <p className="mt-3 text-indigo-100/90">This payment link has expired.</p>
          <p className="mt-2 text-sm text-indigo-200/70">Please ask for a new payment link. Do not pay this QR.</p>
        </div>
      </main>
    )
  }

  return (
    <main className="min-h-screen flex items-center justify-center px-5 py-10">
      <div className="glass max-w-md w-full p-7 text-center">
        <p className="text-sm font-bold tracking-wide text-indigo-200/80">KALAM PAY GATEWAY</p>
        <h1 className="mt-1 text-2xl font-extrabold">Scan &amp; Pay</h1>
        <p className="mt-1 text-indigo-100/90">Pay to <b>{data.payee_name || 'Kalam Pay Gateway'}</b></p>
        {title && <p className="mt-1 text-sm text-indigo-200/80">{title}</p>}

        <div className="mx-auto mt-5 w-fit rounded-2xl bg-white p-3 shadow-lg">
          <img src={data.qr_code_url} alt="UPI payment QR code" width={260} height={260} />
        </div>

        <p className="mt-4 text-sm text-indigo-200/80">Pay exact amount</p>
        <p className="text-4xl font-extrabold">{rupees(data.payable_amount)}</p>
        <p className="mt-1 text-sm text-amber-200">Exact amount only — do not change the paise.</p>

        <a href={data.upi_intent} className="btn btn-green mt-5 w-full text-lg">
          Pay with UPI App
        </a>

        <p className="mt-5 text-indigo-100">
          ⏳ Waiting for payment… <b>{countdown}</b>
        </p>
        <p className="mt-1 text-xs text-indigo-200/60">
          After paying, stay on this page — it will show Payment Success automatically.
        </p>
      </div>
    </main>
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
